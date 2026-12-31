"""Registrazione dei dispositivi e manifest delle capability (SPECIFICHE.md §4-§5)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse, HTMLResponse

from . import capacita, esecuzione, pagine, regole, store, tentativi
from .models import (
    EventoRequest, Manifest, ManifestResponse, PairRequest, PairResponse,
)
from .admin import richiedi_admin
from .security import dispositivo_autenticato

log = logging.getLogger("domusmind.devices")
router = APIRouter(prefix="/api/v1", tags=["dispositivi"])

# Oltre questa soglia il dispositivo non ha fatto il suo lavoro di
# ridimensionamento, e vale la pena dirglielo invece di accettare in silenzio.
LIMITE_IMMAGINE_BYTE = 4 * 1024 * 1024

# I tentativi di accoppiamento falliti. Sei cifre si indovinano in fretta se si
# può provare in fretta: vedi `tentativi.py`.
_tentativi = tentativi.Tentativi()


@router.get("/pairing-code")
def codice_pairing_corrente(_: None = Depends(richiedi_admin)) -> dict[str, str]:
    """Il codice in corso di validità, senza invalidarlo. Serve a rileggerlo."""
    codice, scadenza = store.codice_pairing_valido()
    return {"pairing_code": codice, "expires_at": scadenza}


@router.post("/pairing-codes")
def nuovo_codice_pairing(_: None = Depends(richiedi_admin)) -> dict[str, str]:
    """
    Emette un codice **nuovo**, invalidando di fatto il precedente per chi se
    l'era annotato. Da usare solo per revocare, non per consultare: per leggere
    quello corrente c'è `GET /pairing-code`.

    Riservato all'amministratore (§5.4).
    """
    codice, scadenza = store.genera_codice_pairing()
    log.warning("Nuovo codice di accoppiamento: %s (scade %s)", codice, scadenza)
    return {"pairing_code": codice, "expires_at": scadenza}


@router.post("/devices/pair", response_model=PairResponse)
def accoppia(richiesta: PairRequest, request: Request) -> PairResponse:
    chiamante = request.client.host if request.client else "sconosciuto"

    bloccato = _tentativi.bloccato(chiamante)
    if bloccato:
        log.warning("Accoppiamento bloccato per %s: %s", chiamante, bloccato)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Troppi tentativi. Riprova fra {bloccato}.",
        )

    if not store.consuma_codice_pairing(richiesta.pairing_code):
        rimasti = _tentativi.fallito(chiamante)
        log.warning(
            "Accoppiamento rifiutato per %s da %s: codice non valido (%d tentativi rimasti)",
            richiesta.device_id, chiamante, rimasti,
        )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Codice di accoppiamento non valido, già usato o scaduto",
        )

    _tentativi.riuscito(chiamante)
    api_key = store.registra_dispositivo(richiesta.device_id, richiesta.kind, richiesta.name)
    store.segna_visto(
        richiesta.device_id,
        richiesta.ip or (request.client.host if request.client else None),
    )

    log.info("Dispositivo accoppiato: %s (%s)", richiesta.device_id, richiesta.kind)
    return PairResponse(device_id=richiesta.device_id, api_key=api_key)


@router.post("/devices/{device_id}/manifest", response_model=ManifestResponse)
def invia_manifest(
    device_id: str,
    manifest: Manifest,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> ManifestResponse:
    if device["device_id"] != device_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La API key non appartiene a questo dispositivo",
        )

    dati = manifest.model_dump()
    dati["capabilities"] = capacita.togli_collisioni(dati["capabilities"], device_id)
    store.salva_manifest(device_id, dati)

    locations = dati["context"].get("locations", [])
    log.info(
        "Manifest da %s: %d capability, %d location %s",
        device_id, len(dati["capabilities"]), len(locations), locations,
    )
    return ManifestResponse(
        ok=True,
        capabilities=len(dati["capabilities"]),
        locations=len(locations),
    )


@router.get("/devices")
def elenco(_: None = Depends(richiedi_admin)) -> list[dict[str, Any]]:
    """Elenco dei dispositivi: la rubrica di §5.1. Riservata all'amministratore."""
    return [
        {
            "device_id": d["device_id"],
            "kind": d["kind"],
            "name": d["name"],
            "paired_at": d["paired_at"],
            "last_seen_at": d["last_seen_at"],
            "last_seen_ip": d["last_seen_ip"],
            "manifest_ricevuto": d["manifest"] is not None,
        }
        for d in store.elenco_dispositivi()
    ]


@router.post("/devices/{device_id}/eventi")
def ricevi_evento(
    device_id: str,
    evento: EventoRequest,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> dict[str, Any]:
    """
    Un dispositivo segnala che è successo qualcosa (§4.3).

    Va nel verso dispositivo → piattaforma, come tutto il resto: nessun canale
    persistente e nessuna porta in ascolto dentro casa (§3.1). Un evento non
    fa partire niente da solo — in M10 sarà l'innesco di una regola, e sarà la
    regola a decidere cosa farne.
    """
    if device["device_id"] != device_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La API key non appartiene a questo dispositivo",
        )

    # `posizione` non è un evento come gli altri: è **l'unico canale** da cui
    # la piattaforma impara dove si trova un dispositivo. Arriva quando cambia
    # davvero — non a ogni battito — e per questo va scritto nello stato prima
    # di qualunque altra cosa.
    if evento.type == "posizione":
        stato = dict(store.stato_corrente(device_id))
        stato["location"] = (evento.data or {}).get("stanza")
        store.aggiorna_stato(device_id, stato)

    # **«Fermati» detto a voce deve fermare anche il piano, non solo le ruote.**
    #
    # Il fast-path sul robot ferma il movimento senza passare da qui, ed è
    # giusto così: fermarsi non deve mai dipendere dalla rete. Ma un piano
    # `sempre:` non sta nelle ruote — sta qui — e un robot che si ferma e dopo
    # tre secondi riparte perché la piattaforma gli consegna il passo successivo
    # è un robot che non ubbidisce. Chi è nella stanza deve poterlo fermare
    # parlando, non solo da una pagina web.
    if evento.type == "ferma_piano":
        fermato = esecuzione.ferma(f"s-{device_id}")
        # Anche qui: chi dice «fermati» non vuole che riparta al battito dopo.
        in_coda = store.svuota_subito(device_id)
        # Chi ha fermato parlando è una persona nella stanza, e resta scritto
        # così: l'ordine non si chiude in modo anonimo.
        store.segna_interrotto(fermato, "fermato a voce")
        if fermato or in_coda:
            log.info("Piano fermato dal dispositivo %s%s", device_id,
                     f" (e {in_coda} in attesa buttate via)" if in_coda else "")

    id_evento = store.registra_evento(device_id, evento.type, evento.data)
    log.info("Evento %d da %s: %s %s", id_evento, device_id, evento.type, evento.data or "")

    # Un evento non fa partire niente di suo: sono le regole a decidere se
    # significa qualcosa, e quali (§4.3).
    scattate = regole.valuta("evento", device_id, evento.type)
    return {"id": id_evento, "regole": scattate}


@router.post("/devices/{device_id}/mappa")
async def ricevi_mappa(
    device_id: str,
    request: Request,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> dict[str, Any]:
    """
    Riceve la mappa che un dispositivo ha costruito girando per l'edificio.

    **Sostituisce la precedente**: una mappa è uno stato corrente, non una
    cronaca. Arriva su richiesta — la capacità `manda_mappa` — e non a ogni
    battito: la pianta di un edificio non cambia abbastanza da giustificare un
    centinaio di kilobyte ogni venti secondi.

    Quello che conta non è la griglia ma **il sistema di riferimento**: scala,
    origine e punti con nome. I nomi dei punti sono gli stessi delle
    destinazioni di navigazione, quindi chi disegna la pianta può trasformare un
    punto in un comando senza tradurre niente.

    Qui non si valida la forma della griglia: ci pensa chi la disegna, che è
    l'unico che sa cosa farsene. Si verifica invece che i campi del riferimento
    ci siano, perché una mappa senza scala non è una mappa — è un'immagine.
    """
    if device["device_id"] != device_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La API key non appartiene a questo dispositivo",
        )

    corpo = await request.json()
    mancanti = [c for c in ("larghezza", "altezza", "risoluzione", "griglia")
                if not corpo.get(c)]
    if mancanti:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"mappa senza {', '.join(mancanti)}: senza scala non è una mappa",
        )

    store.scrivi_mappa(device_id, corpo)
    log.info(
        "[%s] mappa %sx%s a %s m, %s punti con nome",
        device_id, corpo.get("larghezza"), corpo.get("altezza"),
        corpo.get("risoluzione"), len(corpo.get("punti") or []),
    )
    return {"esito": "accettata", "punti": len(corpo.get("punti") or [])}


@router.post("/devices/{device_id}/immagini")
async def ricevi_immagine(
    device_id: str,
    request: Request,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> dict[str, Any]:
    """
    Riceve una fotografia dal dispositivo e la associa a lui.

    JPEG grezzo nel corpo, metadati negli header: il contenuto è uno solo e non
    vale la pena di un multipart. Il dispositivo la rimpicciolisce prima di
    inviarla — 13 megapixel non servono a nessuno e peserebbero su rete e disco.
    """
    if device["device_id"] != device_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La API key non appartiene a questo dispositivo",
        )

    jpeg = await request.body()
    if not jpeg:
        raise HTTPException(status_code=400, detail="Corpo vuoto: nessuna immagine")
    if len(jpeg) > LIMITE_IMMAGINE_BYTE:
        raise HTTPException(
            status_code=413,
            detail=f"Immagine troppo grande ({len(jpeg) // 1024} KB): "
                   f"il dispositivo deve ridimensionarla prima di inviarla",
        )

    def intero(nome: str) -> int | None:
        valore = request.headers.get(nome)
        return int(valore) if valore and valore.isdigit() else None

    id_immagine = store.salva_immagine(
        device_id=device_id,
        jpeg=jpeg,
        larghezza=intero("X-Larghezza"),
        altezza=intero("X-Altezza"),
        action_id=request.headers.get("X-Azione"),
    )

    # Se l'immagine nasce da un passo di un piano in corso, il piano se la
    # ricorda: è così che un `send_email` più avanti sa quale foto allegare.
    azione_id = request.headers.get("X-Azione")
    esecuzione.ricorda_immagine(device_id, azione_id, id_immagine)
    regole.valuta(
        "immagine", device_id,
        da_una_regola=esecuzione.nato_da_una_regola(azione_id),
    )

    log.info(
        "Immagine %d da %s: %d KB, %sx%s",
        id_immagine, device_id, len(jpeg) // 1024,
        intero("X-Larghezza"), intero("X-Altezza"),
    )
    return {"id": id_immagine, "bytes": len(jpeg)}


# ── contenuti multimediali ─────────────────────────────────────────────────

@router.get("/contenuti")
def risolvi_contenuto(
    nome: str,
    request: Request,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> dict[str, Any]:
    """
    Da un nome all'indirizzo da cui si riproduce.

    **Il robot riceve un nome, non un URL.** È una chiamata in più, e si
    guadagna che il manifest dica la verità: il dispositivo dichiara di
    accettare `nome`, e `nome` riceve. L'alternativa era che la piattaforma
    infilasse nell'azione dei parametri che il manifest non dichiara — cioè
    che il documento con cui il robot si presenta descrivesse qualcos'altro.

    `autenticato` dice se serve la chiave del dispositivo per scaricare. Vale
    per i contenuti caricati qui, che stanno dietro la stessa porta di tutto il
    resto; un collegamento a un NAS di casa se la vede da sé. Il robot non deve
    indovinarlo guardando l'indirizzo.
    """
    # Il nome viaggia come parametro di ricerca, non dentro il percorso: i
    # contenuti li battezza una persona, e «Il compleanno di Anna 2024» ha
    # spazi e potrebbe avere una barra, che dentro un percorso diventerebbe un
    # indirizzo diverso invece che un nome.
    riga = store.contenuto_per_nome(nome)
    if riga is None:
        raise HTTPException(status_code=404, detail=f"Nessun contenuto di nome «{nome}»")

    if riga["tipo"] == "youtube":
        # Il robot non riceve il link di YouTube: riceve **la pagina del
        # lettore**, già pronta. Così non deve sapere niente di YouTube — né
        # come si estrae un identificativo, né che esiste una IFrame API — e
        # il giorno in cui quel lettore cambia non si ricompila l'APK.
        indirizzo = str(request.url_for("lettore_youtube_dispositivo",
                                        id_contenuto=riga["id"]))
        autenticato = True
    elif riga["url"]:
        indirizzo, autenticato = riga["url"], False
    else:
        indirizzo = str(request.url_for("file_contenuto_dispositivo", id_contenuto=riga["id"]))
        autenticato = True

    return {
        "nome": riga["nome"],
        "tipo": riga["tipo"],
        "url": indirizzo,
        "autenticato": autenticato,
        "secondi": riga["secondi"] or store.SECONDI_IMMAGINE,
        # Il robot deve sapere **prima di far partire** se questo contenuto
        # finirà. Dedurlo guardando l'indirizzo sarebbe la solita scorciatoia
        # plausibile e sbagliata: un `.mp3` può essere una canzone di tre
        # minuti o lo stesso identico indirizzo di una radio che trasmette da
        # trent'anni. Non si vede dall'estensione, si sa perché qualcuno l'ha
        # dichiarato quando l'ha aggiunto.
        "continuo": bool(riga["continuo"]),
    }


@router.get("/contenuti/{id_contenuto}/youtube", name="lettore_youtube_dispositivo",
            response_class=HTMLResponse)
def lettore_youtube_dispositivo(
    id_contenuto: int,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
) -> HTMLResponse:
    """La pagina del lettore YouTube, al dispositivo che sta per riprodurlo."""
    riga = store.contenuto(id_contenuto)
    if riga is None or riga["tipo"] != "youtube":
        raise HTTPException(status_code=404, detail="Non \u00e8 un video di YouTube")
    id_video = store.id_youtube(riga["url"])
    if not id_video:
        # La riga dice youtube ma l'indirizzo non lo \u00e8 pi\u00f9: pu\u00f2 succedere solo
        # se qualcuno ha modificato il database a mano, e tacere qui
        # produrrebbe uno schermo nero senza spiegazione.
        raise HTTPException(status_code=422,
                            detail=f"L'indirizzo di \u00ab{riga['nome']}\u00bb non \u00e8 di YouTube")
    return HTMLResponse(pagine.lettore_youtube(id_video))


@router.get("/contenuti/{id_contenuto}/file", name="file_contenuto_dispositivo")
def file_contenuto_dispositivo(
    id_contenuto: int,
    device: dict[str, Any] = Depends(dispositivo_autenticato),
):
    """Il file di un contenuto caricato, al dispositivo che lo sta riproducendo."""
    riga = store.contenuto(id_contenuto)
    if riga is None or not riga["file"]:
        raise HTTPException(status_code=404, detail="Contenuto inesistente")
    percorso = store.CARTELLA_CONTENUTI / riga["file"]
    if not percorso.exists():
        raise HTTPException(status_code=404, detail="Il file non c'è più")
    return FileResponse(percorso)
