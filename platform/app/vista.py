"""
La porta per i clienti: lettura in JSON, per programmi che non sono dispositivi.

**Perché esiste invece di far leggere lo stesso SQLite.** La scorciatoia
funziona il primo giorno: il file è lì, `sqlite3` lo apre in sola lettura, e in
mezz'ora O.C.I.O. mostra qualcosa. È anche **il modo esatto in cui due progetti
separati smettono di esserlo senza che nessuno se ne accorga** — perché da quel
momento ogni colonna di questo database diventa un'interfaccia pubblica, e
rinominarne una rompe un cruscotto che gira in una struttura. Qui invece la
forma di quello che esce è scritta in un posto solo, e il database resta libero
di cambiare.

**Questa porta quasi non scrive, ed è voluto.** Un errore nel codice di lettura
fa vedere un numero sbagliato; un errore in quello di scrittura fa muovere un
robot in una stanza con dentro una persona. Per questo le scritture sono tre
sole, stanno in fondo, e ciascuna porta scritto perché c'è:

* `POST /comandi` — «esegui questa procedura, per nome». È l'unica che fa
  succedere qualcosa nel mondo fisico.
* `POST /comandi/ferma` — il suo rimedio, e **per questo non è un'eccezione ma
  una conseguenza**: una porta che concede di mandare il robot da qualche parte
  e non di richiamarlo lascia l'interruttore su una pagina che l'operatore non
  ha aperta.
* `POST /conservazione` — per quanti giorni si tengono le fotografie e il
  registro. Non muove niente e non apre niente: completa O-19, le cui altre due
  gambe (il consenso e il registro delle aperture) stanno già nel cruscotto.

Tutto il resto legge. Niente prese in carico, **niente cancellazione di singole
immagini**: quella resta all'amministrazione, perché una fotografia che sparisce
su richiesta di chi la guardava toglie senso al registro di chi l'ha guardata.

**L'istante sta in ogni risposta**, accanto a ogni dato, insieme alla sua età in
secondi calcolata qui. È il requisito O-10 e non è un abbellimento: un cruscotto
che mostra «tutto a posto» senza dire di quando non distingue una casa
tranquilla da una rete caduta, e la seconda è un'emergenza. L'età si calcola
**sul server** di proposito: un monitor acceso in struttura da mesi può avere
l'orologio alla deriva, e un'età calcolata da lui sarebbe sbagliata proprio
quando conta.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Response, status
from pydantic import BaseModel

from . import compiti, esecuzione, pianta, store
from .security import ClienteAutenticato

log = logging.getLogger("domusmind.vista")

router = APIRouter(prefix="/api/v1/vista", tags=["vista"])


# ── il tempo, che è il dato più importante di tutti ────────────────────────

def _eta_s(istante: str | None) -> float | None:
    """
    Quanti secondi fa. `None` quando l'istante manca — e `None` **non è zero**:
    zero vorrebbe dire «adesso», che è la bugia opposta.
    """
    if not istante:
        return None
    try:
        quando = datetime.fromisoformat(istante)
    except ValueError:
        # Un istante illeggibile è un difetto, ma non deve far cadere la
        # risposta intera: chi legge vede un campo nullo e il registro dice
        # perché. Inventare un'età qui sarebbe peggio del campo mancante.
        log.warning("Istante non interpretabile: %r", istante)
        return None
    if quando.tzinfo is None:
        quando = quando.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - quando).total_seconds(), 1)


def _quando(istante: str | None) -> dict[str, Any]:
    """Un istante e la sua età, sempre insieme. Mai l'uno senza l'altro."""
    return {"istante": istante, "eta_s": _eta_s(istante)}


def _risposta(**contenuto: Any) -> dict[str, Any]:
    """
    Ogni risposta dice **quando è stata costruita**, non solo cosa contiene.

    Serve a chi legge per sapere se sta guardando una pagina ricaricata o una
    ferma da un'ora in una scheda dimenticata aperta — distinzione che sembra
    pedante finché il cruscotto non resta acceso una notte intera.
    """
    return {"adesso": store.adesso(), **contenuto}


# ── lo stato del flusso (§8.3) ─────────────────────────────────────────────
#
# **Tre fatti distinti, non un acceso/spento.** Il requisito O-9 del cruscotto
# ne ha bisogno perché una stanza può essere *coperta e silenziosa* oppure
# *coperta e muta*, e la seconda è il guasto peggiore: somiglia alla quiete.
# Finché la piattaforma rispondeva «acceso», le due cose arrivavano identiche —
# è successo davvero, con una telecamera puntata contro il sole.

#: Tre battiti persi. Gli agenti battono ogni 20 secondi (misurato: entrambi),
#: quindi sotto questa soglia un silenzio è un ritardo di rete, sopra è un
#: dispositivo che non c'è.
VIVO_ENTRO_S = 70.0

#: Oltre questo, il flusso è fermo. Gli agenti usano la stessa soglia per
#: dichiararlo nei loro registri, e tenerla uguale evita che piattaforma e
#: agente diano due risposte diverse alla stessa domanda.
FLUSSO_FERMO_OLTRE_S = 45.0


def _flusso(manifest: dict[str, Any], stato: dict[str, Any],
            eta_contatto: float | None) -> dict[str, Any]:
    """
    I tre fatti di §8.3, tenuti separati di proposito, più una parola di sintesi.

    **Le sintesi sono quattro, non sei.** La prima stesura distingueva
    *irraggiungibile*, *non riferito* e *non dichiarato*: tre modi di dire «non
    so» che per chi guarda uno schermo sono la stessa cosa, e che si
    distinguono già leggendo `perche`. Tre stati sono quelli che il requisito
    chiede; il quarto — `non_so` — è l'unico in più, e serve perché tacere
    sarebbe peggio.

    - **configurato** — dichiara di saper guardare. Si legge dal manifest.
    - **raggiungibile** — ha parlato da poco. Si legge dall'età del contatto.
    - **produce** — stanno davvero arrivando fotogrammi.

    `produce` vale `None`, e non `False`, quando non si può sapere: un
    dispositivo irraggiungibile non *sta* producendo fotogrammi, ma dire di no
    affermerebbe una misura che nessuno ha fatto. Chi disegna una stanza deve
    poter distinguere «non guarda» da «non so se guarda».

    ⚠️ **`flusso_fermo_da_s` è una misura, non una bandiera.** La OAK-D lo manda
    a ogni battito: è il tempo dall'ultima rilevazione, e 2 secondi vuol dire
    che sta benissimo. Trattare la presenza del campo come «fermo» — che era la
    lettura istintiva, e che un altro agente in casa giustificherebbe perché lo
    manda solo da fermo — avrebbe fatto risultare guasta la OAK-D a ogni
    battito. Si confronta con una soglia, non si guarda se c'è.
    """
    capacita = {c.get("name") for c in manifest.get("capabilities") or []}
    configurato = "start_detection" in capacita

    if not configurato:
        # Il robot: di fotogrammi non parla. **Un campo che risponde sempre
        # «spento» su un dispositivo che non ha un flusso è indistinguibile da
        # un guasto**, quindi qui si dichiara che la domanda non si applica.
        return {
            "configurato": False, "raggiungibile": eta_contatto is not None
            and eta_contatto <= VIVO_ENTRO_S,
            "produce": None, "sintesi": "non_so",
            "perche": "questo dispositivo non dichiara di saper guardare",
            "fotogrammi_ultimo_battito": None, "fermo_da_s": None,
        }

    raggiungibile = eta_contatto is not None and eta_contatto <= VIVO_ENTRO_S
    acceso = stato.get("detection_active")
    fotogrammi = stato.get("fotogrammi")
    fermo_da = stato.get("flusso_fermo_da_s")

    comune = {
        "configurato": True,
        "raggiungibile": raggiungibile,
        "fotogrammi_ultimo_battito": fotogrammi,
        "fermo_da_s": fermo_da,
    }

    if not raggiungibile:
        quanto = (f"non parla da {eta_contatto:.0f} s" if eta_contatto is not None
                  else "non ha mai parlato")
        return {**comune, "produce": None, "sintesi": "non_so",
                "perche": quanto}

    if acceso is None:
        # Raggiungibile ma non ha ancora detto se guarda: succede nei primi
        # secondi dopo un riavvio della piattaforma, che tiene lo stato in
        # memoria.
        return {**comune, "produce": None, "sintesi": "non_so",
                "perche": "non ha ancora riferito se il rilevamento è acceso"}

    if not acceso:
        return {**comune, "produce": False, "sintesi": "spento",
                "perche": "il rilevamento è spento: è giusto che non arrivi niente"}

    if fermo_da is not None and float(fermo_da) > FLUSSO_FERMO_OLTRE_S:
        # **Il guasto che somiglia alla quiete.** Acceso, raggiungibile, e non
        # arriva niente: senza questa distinzione una stanza non sorvegliata
        # sembra una stanza tranquilla.
        return {**comune, "produce": False, "sintesi": "muto",
                "perche": f"rilevamento acceso ma nessuna immagine da"
                          f" {float(fermo_da):.0f} s"}

    if fotogrammi == 0:
        return {**comune, "produce": False, "sintesi": "muto",
                "perche": "rilevamento acceso ma zero fotogrammi analizzati"
                          " nell'ultimo battito"}

    if fotogrammi:
        return {**comune, "produce": True, "sintesi": "produce",
                "perche": f"{fotogrammi} fotogrammi analizzati nell'ultimo battito"}

    # Acceso, vivo, ma il conteggio non è arrivato: la OAK-D lo manda, la EZVIZ
    # solo da accesa. Non si inventa un sì né un no.
    return {**comune, "produce": None, "sintesi": "non_so",
            "perche": "rilevamento acceso, ma non ha riferito quanti fotogrammi"
                      " ha analizzato"}


# ── dispositivi ────────────────────────────────────────────────────────────

def _dispositivo_visto(device: dict[str, Any]) -> dict[str, Any]:
    """
    Un dispositivo come lo vede un cliente.

    **Tre tempi distinti, e confonderli è il difetto che questa funzione
    esiste per evitare:**

    - `accoppiato_il` — da quando esiste;
    - `contatto` — l'ultima volta che ha parlato, per qualunque ragione;
    - `stato.quando` — l'ultima volta che ha detto **come sta**.

    Non sono lo stesso istante. Un dispositivo che carica una fotografia
    aggiorna il contatto senza dire niente di sé, e usare il contatto come età
    dello stato farebbe sembrare fresca una posizione di un'ora prima. Chi
    disegna un pallino su una mappa ha bisogno del secondo tempo, non del primo.
    """
    manifest = store.leggi_manifest(device["device_id"]) or {}
    contesto = manifest.get("context") or {}
    stato = store.stato_corrente(device["device_id"])

    return {
        "device_id": device["device_id"],
        "tipo": device["kind"],
        "nome": device.get("name"),
        "accoppiato_il": device["paired_at"],
        "contatto": _quando(device.get("last_seen_at")),
        "stato": {
            # Quello che il dispositivo ha riferito, **così come l'ha detto**.
            # Nessuna normalizzazione: le chiavi le sceglie chi misura, e
            # tradurle qui vorrebbe dire tenere allineate due liste.
            "dati": stato,
            "quando": _quando(store.stato_detto_il(device["device_id"])),
            # `in_memoria` dice perché `quando` può essere nullo con un
            # dispositivo vivo: lo stato si azzera a ogni riavvio della
            # piattaforma e si ricostruisce al primo battito. Senza questa
            # riga, «non so come sta» e «è morto» si confondono.
            "in_memoria": True,
        },
        # Quello che **dichiara** di saper fare e di saper riferire, contro
        # quello che ha riferito davvero. Il robot dichiara `state: []` e manda
        # comunque posizione e batteria: la differenza è reale e va vista, non
        # nascosta scegliendo una delle due.
        "dichiara": {
            "capacita": [c.get("name") for c in manifest.get("capabilities") or []],
            "stato": [s.get("name") for s in manifest.get("state") or []],
            "eventi": [e.get("name") for e in manifest.get("events") or []],
            "luoghi": contesto.get("locations") or [],
        },
        # §8.3: configurato, raggiungibile, sta producendo fotogrammi — tre
        # fatti distinti, perché «coperta ma muta» e «coperta e tranquilla»
        # sono la stessa cosa per chi legge un acceso/spento.
        "flusso": _flusso(
            manifest, stato, _eta_s(device.get("last_seen_at"))
        ),
        "ha_mappa": store.mappa(device["device_id"]) is not None,
    }


@router.get("/dispositivi")
def dispositivi(_: dict[str, Any] = ClienteAutenticato) -> dict[str, Any]:
    return _risposta(
        dispositivi=[_dispositivo_visto(d) for d in store.elenco_dispositivi()]
    )


@router.get("/dispositivi/{device_id}")
def dispositivo(
    device_id: str, _: dict[str, Any] = ClienteAutenticato
) -> dict[str, Any]:
    device = store.dispositivo(device_id)
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dispositivo sconosciuto")
    return _risposta(dispositivo=_dispositivo_visto(device))


# ── eventi ─────────────────────────────────────────────────────────────────

#: Un tetto, perché un cliente non deve poter chiedere tutto il registro in una
#: volta e far finire la memoria alla piattaforma che tiene in piedi la casa.
MASSIMO_EVENTI = 200


@router.get("/eventi")
def eventi(
    quanti: int = Query(default=50, ge=1, le=MASSIMO_EVENTI),
    device_id: str | None = None,
    _: dict[str, Any] = ClienteAutenticato,
) -> dict[str, Any]:
    """
    Gli eventi, **con i loro dati grezzi**.

    O-2 chiede che un operatore possa vedere l'evidenza dietro una
    segnalazione. Riassumere qui — «possibile caduta» e basta — toglierebbe
    proprio il margine, l'altezza, il tempo: i numeri che distinguono una
    persona caduta da una che si è chinata a raccogliere una pantofola. Chi
    legge decide cosa mostrare; chi scrive non decide cosa nascondere.
    """
    fuori = []
    for e in store.eventi(quanti=quanti, device_id=device_id):
        fuori.append({
            "id": e["id"],
            "device_id": e["device_id"],
            "tipo": e["tipo"],
            "quando": _quando(e["at"]),
            "dati": json.loads(e["dati"]) if e["dati"] else None,
        })
    return _risposta(
        eventi=fuori,
        # Il totale conservato, che non è il numero di righe qui sopra. Serve a
        # non far credere che «50 eventi» sia tutto quello che è successo.
        totale_conservati=store.conta_eventi(device_id),
    )


# ── immagini ───────────────────────────────────────────────────────────────

MASSIMO_IMMAGINI = 200


@router.get("/immagini")
def immagini(
    quante: int = Query(default=24, ge=1, le=MASSIMO_IMMAGINI),
    device_id: str | None = None,
    _: dict[str, Any] = ClienteAutenticato,
) -> dict[str, Any]:
    """
    L'elenco, **senza i byte**. Le fotografie si chiedono una per una.

    Non è pigrizia: infilarle in base64 in un elenco vorrebbe dire spedire
    qualche megabyte a ogni ricaricamento di pagina, e soprattutto vorrebbe
    dire che ogni apertura dell'elenco è un'apertura di tutte le immagini.
    O-19 chiede di tracciare chi guarda cosa, e con un elenco che le contiene
    tutte quella domanda non ha più risposta.
    """
    fuori = []
    for i in store.ultime_immagini(quante=quante, device_id=device_id):
        fuori.append({
            "id": i["id"],
            "device_id": i["device_id"],
            "quando": _quando(i["at"]),
            "byte": i["bytes"],
            "larghezza": i["width"],
            "altezza": i["height"],
            # Quale azione l'ha prodotta: è il filo che lega una fotografia
            # all'evento che l'ha fatta scattare, e senza di esso un archivio
            # di immagini è un mucchio di immagini.
            "azione_id": i["action_id"],
            "file": f"/api/v1/vista/immagini/{i['id']}/file",
        })
    return _risposta(immagini=fuori, totale_conservate=store.conta_immagini(device_id))


@router.get("/immagini/{id_immagine}/file")
def immagine_file(
    id_immagine: int, _: dict[str, Any] = ClienteAutenticato
) -> Response:
    riga = store.immagine(id_immagine)
    if riga is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Immagine sconosciuta")

    # **Relativo a `CARTELLA_IMMAGINI`, non assoluto.** La colonna contiene
    # `device_id/nome.jpg`: risolverla da sola la cercherebbe nella cartella da
    # cui è stato avviato il processo, che è un posto diverso a ogni macchina e
    # vuoto su tutte. Stessa risoluzione dell'amministrazione, di proposito.
    percorso = store.CARTELLA_IMMAGINI / riga["file"]
    if not percorso.is_file():
        # La riga c'è e il file no. **Si dice**, invece di restituire un
        # quadrato vuoto: è lo stato in cui resta una cancellazione interrotta,
        # ed è l'unico modo per accorgersene.
        raise HTTPException(
            status.HTTP_410_GONE,
            "La fotografia è registrata ma il file non c'è più",
        )
    return Response(content=percorso.read_bytes(), media_type="image/jpeg")


# ── la mappa ───────────────────────────────────────────────────────────────

@router.get("/mappa/{device_id}")
def mappa(
    device_id: str,
    griglia: bool = Query(
        default=False,
        description="Include le celle in base64. Pesante: per disegnare lo"
                    " sfondo c'è il PNG, che è trenta volte più piccolo.",
    ),
    _: dict[str, Any] = ClienteAutenticato,
) -> dict[str, Any]:
    """
    Il sistema di riferimento, i punti con nome e i muri virtuali.

    **La griglia resta fuori salvo richiesta.** Misurato su questa porta il 16
    ottobre, con la mappa vera del robot (223 × 333 celle): 923 byte senza
    griglia, **99.948 con**, e il PNG dello stesso contenuto ne pesa **3.278**.
    Chi disegna uno sfondo vuole il PNG; chi vuole sapere se una cella è libera
    chiede `griglia=true` e se la legge.

    La parte preziosa non è il disegno, è la **trasformazione**: scala, origine
    e punti con nome sono misurati e i nomi combaciano esattamente con le
    destinazioni di navigazione. Un punto toccato sulla pianta è già un comando
    eseguibile, senza strato di traduzione da tenere allineato.
    """
    dati = store.mappa(device_id)
    if dati is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Questo dispositivo non ha mai mandato una mappa",
        )

    fuori = {
        "device_id": device_id,
        "map_id": dati.get("map_id"),
        "ricevuta": _quando(dati.get("ricevuta")),
        "larghezza": dati["larghezza"],
        "altezza": dati["altezza"],
        "risoluzione": dati["risoluzione"],
        "origine_x": dati["origine_x"],
        "origine_y": dati["origine_y"],
        "codifica": dati.get("codifica"),
        "punti": dati.get("punti") or [],
        "muri": dati.get("muri") or [],
        "sfondo": f"/api/v1/vista/mappa/{device_id}/sfondo.png",
    }
    if griglia:
        fuori["griglia"] = dati["griglia"]
    return _risposta(mappa=fuori)


#: Non `/mappa/{device_id}.png`. Un percorso che finisce con un'estensione
#: dentro un segmento variabile viene catturato dalla rotta generica qui sopra —
#: `device_id` diventa `"temi-12c62fe0.png"` e il PNG non si raggiunge mai, a
#: seconda dell'ordine in cui le rotte sono dichiarate. Un segmento in più costa
#: niente e toglie la dipendenza dall'ordine.
@router.get("/mappa/{device_id}/sfondo.png")
def mappa_png(device_id: str, _: dict[str, Any] = ClienteAutenticato) -> Response:
    """
    Lo sfondo, in scala di grigi.

    **L'ignoto non ha il colore del libero**, e non è un dettaglio grafico: il
    2,7 % di queste celle è un ostacolo confermato e il 56 % non è mai stato
    visitato. Dare agli ultimi il colore dei primi dichiarerebbe esplorato
    metà edificio — difetto già commesso una volta, in uno strumento che
    sembrava funzionare benissimo.
    """
    dati = store.mappa(device_id)
    if dati is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "Questo dispositivo non ha mai mandato una mappa",
        )
    return Response(content=pianta.immagine(dati), media_type="image/png")


# ── comandare (§8.5) ───────────────────────────────────────────────────────
#
# **È l'unica scrittura di questa porta che fa succedere qualcosa**, e sta in
# fondo apposta. Tutto il resto qui sopra legge: un errore là fa vedere un
# numero sbagliato, un errore qui fa muovere un robot in una stanza con dentro
# una persona. (Più sotto ce n'è una seconda, la conservazione, che invece non
# muove niente — e lì sta scritto perché è ammessa.)
#
# Quello che **non** concede: scegliere i passi. Un cliente chiede una
# procedura **per nome**, fra quelle che una persona ha scritto
# nell'amministrazione. Non manda una sequenza di azioni, e non può comporne
# una: la regola per cui le capacità di scrittura appartengono ai piani e mai
# alla voce vale anche qui, e vale di più perché qui si entra da fuori.

class Ordine(BaseModel):
    device_id: str
    procedura: str


#: Oltre questo silenzio, il dispositivo non prenderà l'ordine e inutile
#: metterlo in coda: la coda vive in memoria e lui non ci torna. Tre battiti,
#: come per dirlo irraggiungibile.
NON_ORDINARE_OLTRE_S = VIVO_ENTRO_S


@router.post("/comandi", status_code=status.HTTP_201_CREATED)
def comanda(ordine: Ordine, cliente: dict[str, Any] = ClienteAutenticato) -> dict[str, Any]:
    """
    «Fai questa cosa adesso», con un identificativo da seguire.

    **Il rifiuto è immediato e dice perché.** Mettere in coda un ordine per un
    dispositivo spento e rispondere «va bene» è il modo più rapido per far
    aspettare qualcuno davanti a un robot che non si muoverà: la coda vive in
    memoria, e quel robot non la verrà mai a prendere. Meglio un no adesso, con
    scritto il motivo, che un sì che scade in silenzio.
    """
    device = store.dispositivo(ordine.device_id)
    if device is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "Dispositivo sconosciuto"
        )

    piano = store.piano_per_nome(ordine.procedura)
    if piano is None:
        # Si dice **quali** esistono: un nome sbagliato è quasi sempre un nome
        # cambiato, e far cercare l'elenco altrove allunga la strada.
        nomi = [p["nome"] for p in store.piani()]
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"Procedura «{ordine.procedura}» sconosciuta. Ci sono: "
            + (", ".join(nomi) if nomi else "nessuna"),
        )

    eta = _eta_s(device.get("last_seen_at"))
    if eta is None or eta > NON_ORDINARE_OLTRE_S:
        quanto = f"non parla da {eta:.0f} s" if eta is not None else "non ha mai parlato"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"«{device.get('name') or device['device_id']}» {quanto}: non"
            " prenderebbe l'ordine. Riprova quando è collegato.",
        )

    # **Questo dispositivo sa fare questa procedura?**
    #
    # Il controllo esisteva già, ma solo nella pagina d'amministrazione: da
    # questa porta passava tutto. Il 12 novembre 2026 «Tara Pavimento» è stata
    # chiesta al robot due volte, accettata due volte, e le due righe sono
    # rimaste aperte per sempre — la coda vive in memoria e il robot non viene
    # a prendersi un piano che non sa eseguire.
    #
    # Sta **dopo** il controllo del silenzio di proposito: a un dispositivo
    # spento si risponde «non è collegato», che è più utile di «non sa farlo»
    # anche quando sono vere tutte e due. E resta qui anche adesso che il
    # cruscotto raggruppa i pulsanti per dispositivo: quel raggruppamento
    # impedisce di sbagliare **premendo**, questo impedisce di sbagliare a una
    # pagina rimasta aperta in un'altra scheda da prima che il manifest
    # cambiasse.
    passi = json.loads(piano["passi"])
    if not compiti.puo_eseguire(device["device_id"], passi):
        mancanti = sorted(
            compiti.capacita_richieste(passi)
            - {c["name"] for c in (store.leggi_manifest(device["device_id"]) or {}).get("capabilities", [])}
        )
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"«{device.get('name') or device['device_id']}» non può eseguire "
            f"«{piano['nome']}»: non sa fare "
            + (", ".join(mancanti) if mancanti else "questi passi con questi argomenti"),
        )

    id_comando = store.crea_comando(
        device["device_id"], piano["id"], piano["nome"], cliente["nome"]
    )
    store.accoda_subito(device["device_id"], piano["id"], comando_id=id_comando)
    log.info(
        "Comando %d: «%s» su %s, chiesto da %s",
        id_comando, piano["nome"], device["device_id"], cliente["nome"],
    )
    return _risposta(comando=_comando_visto(store.comando(id_comando)))


def _comando_visto(c: dict[str, Any]) -> dict[str, Any]:
    """
    Lo stato di un ordine, in tre istanti distinti.

    **Chiesto, consegnato, concluso non sono la stessa cosa**, e la distanza
    fra il secondo e il terzo è il viaggio del robot: è lì che chi ha dato
    l'ordine si chiede se deve alzarsi e andare a vedere. Un campo solo —
    «fatto sì/no» — nasconderebbe proprio quel momento.
    """
    if c.get("concluso_il"):
        stato = "concluso"
    elif c.get("consegnato_il"):
        stato = "in corso"
    else:
        stato = "in attesa che il dispositivo lo prenda"
    return {
        "id": c["id"],
        "device_id": c["device_id"],
        "procedura": c["procedura"],
        "chiesto_da": c["chiesto_da"],
        "stato": stato,
        "esito": c.get("esito"),
        "chiesto": _quando(c["chiesto_il"]),
        "consegnato": _quando(c.get("consegnato_il")),
        "concluso": _quando(c.get("concluso_il")),
    }


@router.get("/comandi")
def elenco_comandi(
    quanti: int = Query(default=30, ge=1, le=200),
    device_id: str | None = None,
    _: dict[str, Any] = ClienteAutenticato,
) -> dict[str, Any]:
    return _risposta(
        comandi=[_comando_visto(c) for c in store.comandi(quanti, device_id)]
    )


@router.get("/comandi/{id_comando}")
def segui_comando(
    id_comando: int, _: dict[str, Any] = ClienteAutenticato
) -> dict[str, Any]:
    c = store.comando(id_comando)
    if c is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Comando sconosciuto")
    return _risposta(comando=_comando_visto(c))


@router.get("/procedure")
def procedure(_: dict[str, Any] = ClienteAutenticato) -> dict[str, Any]:
    """
    Cosa si può chiedere. **Le scrive una persona nell'amministrazione**, e un
    cliente può solo sceglierne una per nome.

    **Ogni procedura dice anche chi la sa eseguire**, ed è il campo che mancava.
    Senza, un cruscotto non ha altra scelta che indovinare il destinatario — e
    O.C.I.O. indovinava «il primo robot», per tutte. Il 12 novembre 2026 questo
    ha mandato «Tara Pavimento» al robot, che quella capacità non ce l'ha: la
    riga è rimasta in coda per un dispositivo che non sarebbe mai venuto a
    prendersela, in silenzio. E prima ancora aveva mandato al robot «Accendi il
    rilevamento», che il robot **sa** fare: il comando è riuscito, ha acceso il
    sensore del robot invece di quello della telecamera, e il cruscotto ha detto
    «eseguito». Il secondo caso è il peggiore dei due — un pulsante che fallisce
    fa perdere due minuti, uno che riesce facendo la cosa sbagliata fa cercare
    il guasto da un'altra parte.

    `esecutori` è vuoto in due casi che un cliente deve distinguere, e per
    questo c'è anche `serve_un_dispositivo`:

    * la procedura **non chiede niente a nessun dispositivo** — «Riassunto della
      notte» è lavoro della piattaforma. Dire che la sanno eseguire tutti sarebbe
      vero e inutile: non appartiene a nessuno di loro;
    * la procedura **nessuno la può fare adesso** — «Consegna farmaci» dove la
      cassettiera non c'è. Qui l'elenco vuoto è un'informazione, e nasconderla
      sarebbe l'ennesimo modo di far sparire un fatto invece di dirlo.

    `raggiungibile` usa la stessa soglia con cui `POST /comandi` rifiuta un
    dispositivo zitto da troppo: un elenco che offre quello che la porta
    accanto rifiuterebbe è un elenco che mente.
    """
    dispositivi = store.elenco_dispositivi()
    procedure_viste = []

    for p in store.piani():
        passi = json.loads(p["passi"])
        serve = bool(compiti.capacita_richieste(passi))
        if serve:
            adatti = compiti.esecutori(passi, dispositivi)
        else:
            adatti = []
        procedure_viste.append({
            "nome": p["nome"],
            "descrizione": p.get("descrizione") or "",
            "passi": len(passi),
            "serve_un_dispositivo": serve,
            "esecutori": [{
                "device_id": d["device_id"],
                "nome": d.get("name") or d["device_id"],
                "tipo": d["kind"],
                "raggiungibile": _raggiungibile(d),
            } for d in adatti],
            # Quando non lo sa fare nessuno, **si dice cosa manca**: è la
            # differenza fra «questo bottone non c'è» e «qui manca la
            # cassettiera», e solo la seconda si può rimediare.
            "capacita_mancanti": _cosa_manca(passi, dispositivi) if serve and not adatti else [],
        })

    return _risposta(procedure=procedure_viste)


def _raggiungibile(device: dict[str, Any]) -> bool:
    eta = _eta_s(device.get("last_seen_at"))
    return eta is not None and eta <= NON_ORDINARE_OLTRE_S


def _cosa_manca(passi: list[dict[str, Any]],
                dispositivi: list[dict[str, Any]]) -> list[str]:
    """
    Cosa manca **a chi ci va più vicino**, non tutto quello che serve.

    La prima versione di questa funzione rispondeva con l'intero fabbisogno del
    piano, e il 12 novembre 2026 il cruscotto ha scritto che per «Consegna
    farmaci» mancavano `apri_cassetto, goto_location, pausa, say`. Tre di quelle
    quattro il robot le sa fare benissimo: il messaggio faceva sembrare rotto
    tutto l'impianto mentre a mancare era **una cassettiera**.

    «Cosa manca» non ha senso in astratto — ha senso rispetto a un dispositivo.
    Senza esecutori non ce n'è uno ovvio, e si prende quello a cui manca meno:
    è quello che qualcuno può davvero mettere a posto.

    Lista vuota quando nessun **nome** manca: vuol dire che le capacità ci sono
    tutte e a non andare sono gli argomenti — una stanza che quel robot non ha
    sulla mappa, per esempio. È un guasto diverso e non si traveste da capacità
    mancante.
    """
    richieste = compiti.capacita_richieste(passi)
    if not dispositivi:
        return sorted(richieste)

    mancanze: list[set[str]] = []
    for d in dispositivi:
        manifest = store.leggi_manifest(d["device_id"]) or {}
        sue = {c["name"] for c in manifest.get("capabilities", [])}
        mancanze.append(richieste - sue)

    return sorted(min(mancanze, key=len))


@router.get("/conservazione")
def conservazione(_: dict[str, Any] = ClienteAutenticato) -> dict[str, Any]:
    """
    Per quanto si tengono le fotografie (O-19).

    **Zero vuol dire per sempre**, e chi legge deve poterlo dire a chi guarda:
    un archivio che non scade è una scelta, e va scritta sullo schermo invece
    che lasciata intendere.
    """
    giorni = store.giorni_di_conservazione()
    eventi = store.giorni_di_conservazione_eventi()
    return _risposta(conservazione={
        "giorni": giorni,
        "cancella_da_sola": giorni > 0,
        "quante_scadute_adesso": len(store.immagini_scadute(giorni)),
        # Il registro ha la sua durata, e si legge accanto all'altra: sono due
        # risposte alla stessa domanda — per quanto si tengono le cose — e
        # separarle in due pagine le farebbe divergere.
        "eventi_giorni": eventi,
        "eventi_cancella_da_sola": eventi > 0,
        "quanti_eventi_scaduti": store.conta_eventi_scaduti(eventi),
    })


#: Il massimo che si può chiedere da qui. Non è una paura del numero grande: è
#: che oltre l'anno «per quanto le tenete» smette di essere una politica di
#: conservazione e diventa un archivio permanente con una data sopra, e quella
#: decisione non si prende da un modulo di due campi.
CONSERVAZIONE_MASSIMA_GIORNI = 365


class Ferma(BaseModel):
    device_id: str


@router.post("/comandi/ferma")
def ferma(ordine: Ferma, cliente: dict[str, Any] = ClienteAutenticato) -> dict[str, Any]:
    """
    **L'interruttore, dalla parte di chi guarda.**

    Questa porta concede la scrittura pericolosa — «vai in quella stanza» — e
    fino a oggi non concedeva il suo rimedio: il pulsante per fermare stava
    soltanto nell'amministrazione, cioè sulla pagina del tecnico. Chi sta in
    sala di notte poteva mandare il robot da qualche parte e non poteva
    richiamarlo.

    Il commento che accompagna l'interruttore nell'amministrazione lo dice già:
    «qualcuno deve poter essere una persona davanti a una pagina web». La
    pagina che quella persona ha davvero davanti è il cruscotto.

    E con i piani che si ripetono — `sempre:` — non è una comodità: un piano
    che si ricarica da sé gira finché qualcuno non lo ferma.

    **Fermare vuol dire anche «non ricominciare»**: insieme al piano in corso
    si buttano via gli ordini in attesa, altrimenti venti secondi dopo ne parte
    un altro premuto poco prima.
    """
    device = store.dispositivo(ordine.device_id)
    if device is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Dispositivo sconosciuto")

    session_id = f"s-{device['device_id']}"
    fermato = esecuzione.ferma(session_id)
    in_coda = store.svuota_subito(device["device_id"])
    # L'ordine che quel piano stava servendo si chiude dicendo chi l'ha
    # fermato: lasciarlo aperto lo farebbe risultare «in corso» per sempre.
    store.segna_interrotto(fermato, f"fermato da {cliente['nome']}")

    if fermato or in_coda:
        store.registra_evento(device["device_id"], "piano_fermato", {
            "da": cliente["nome"], "in_attesa_buttate": in_coda,
        })
        log.info("Piano fermato da %s: %s%s", cliente["nome"], session_id,
                 f" (e {in_coda} in attesa buttate via)" if in_coda else "")

    # **Si dice anche quando non c'era niente da fermare.** Un pulsante che
    # risponde «fatto» comunque fa credere di aver interrotto qualcosa, e chi
    # l'ha premuto smette di cercare il modo vero di fermare il robot.
    return _risposta(fermato={
        "piano_interrotto": bool(fermato),
        "ordini_buttati": in_coda,
        "c_era_qualcosa": bool(fermato or in_coda),
    })


class Conservazione(BaseModel):
    """
    **Si cambia quello che si nomina.** Un campo omesso non vuol dire zero —
    zero vuol dire «per sempre», che è una scelta — vuol dire «questo lascialo
    com'è». Senza questa distinzione, cambiare la durata delle fotografie da un
    modulo che non parla di eventi azzererebbe la durata degli eventi, e
    nessuno se ne accorgerebbe finché il registro non è sparito.
    """
    giorni: int | None = None
    giorni_eventi: int | None = None


@router.post("/conservazione")
def scrivi_conservazione(
    politica: Conservazione, cliente: dict[str, Any] = ClienteAutenticato
) -> dict[str, Any]:
    """
    **La seconda scrittura di questa porta**, e vale la pena dire perché ce n'è
    una seconda dopo che il commento in cima dice che qui non si scrive.

    Il confine serviva contro una cosa precisa: un errore che fa **muovere** un
    robot in una stanza con dentro una persona. Una durata di conservazione non
    muove niente e non apre niente — cambia per quanti giorni restano le
    fotografie, e il peggio che può fare è cancellarle prima o dopo.

    E sta qui perché le altre due gambe di O-19 stanno già dall'altra parte: il
    consenso è nell'anagrafe del cruscotto, il registro di chi apre quale
    immagine pure. La durata era l'unica rimasta di qua, senza nessuna pagina
    che la scrivesse — leggibile, rispettata dalla pulizia, mostrata
    all'operatore, e impostabile da nessuno. Chi decide per quanto si tengono le
    immagini di una struttura è il coordinatore, non chi ha installato la
    macchina.

    **Zero resta «per sempre»** e si può scegliere: è una politica come le
    altre, purché qualcuno l'abbia scelta invece di ereditarla.

    Da qui passa anche la durata del **registro degli eventi**, che è la stessa
    domanda posta su un'altra cosa. Due manopole, una porta: aprire un terzo
    indirizzo per scrivere un numero avrebbe allargato la superficie di
    scrittura di questa porta senza aggiungere niente.
    """
    def controlla(valore: int | None, cosa: str) -> None:
        if valore is None:
            return
        if valore < 0 or valore > CONSERVAZIONE_MASSIMA_GIORNI:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                f"La conservazione {cosa} va da 0 a"
                f" {CONSERVAZIONE_MASSIMA_GIORNI} giorni. Zero vuol dire"
                " tenerli per sempre.",
            )

    controlla(politica.giorni, "delle immagini")
    controlla(politica.giorni_eventi, "del registro")
    if politica.giorni is None and politica.giorni_eventi is None:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Non hai detto cosa cambiare: serve «giorni», «giorni_eventi» o"
            " tutti e due.",
        )

    def cambia(valore: int | None, chiave: str, leggi, etichetta: str) -> None:
        if valore is None:
            return
        prima = leggi()
        store.scrivi_impostazione(chiave, str(valore))
        # **Si registra il cambio, non lo stato.** Fra sei mesi la domanda non
        # è «quanto vale adesso» — quello si legge — ma «chi l'ha abbassato a
        # tre giorni il mese scorso», e senza questa riga non ha risposta.
        store.registra_evento("piattaforma", "conservazione_cambiata", {
            "cosa": etichetta, "da": prima, "a": valore,
            "chiesto_da": cliente["nome"],
        })
        log.info("Conservazione %s: da %d a %d giorni, chiesto da %s",
                 etichetta, prima, valore, cliente["nome"])

    cambia(politica.giorni, store.CHIAVE_CONSERVAZIONE,
           store.giorni_di_conservazione, "immagini")
    cambia(politica.giorni_eventi, store.CHIAVE_CONSERVAZIONE_EVENTI,
           store.giorni_di_conservazione_eventi, "registro")

    # **Si fa pulizia subito.** Un'impostazione che dice «trenta giorni» e
    # lascia sullo schermo le fotografie di marzo fino al prossimo giro di
    # spazzino fa credere che non abbia funzionato.
    cancellate = store.pulisci_immagini()
    eventi_cancellati = store.pulisci_eventi()

    giorni = store.giorni_di_conservazione()
    eventi = store.giorni_di_conservazione_eventi()
    return _risposta(conservazione={
        "giorni": giorni,
        "cancella_da_sola": giorni > 0,
        "quante_scadute_adesso": len(store.immagini_scadute(giorni)),
        "appena_cancellate": cancellate,
        "eventi_giorni": eventi,
        "eventi_cancella_da_sola": eventi > 0,
        "quanti_eventi_scaduti": store.conta_eventi_scaduti(eventi),
        "eventi_appena_cancellati": eventi_cancellati,
    })
