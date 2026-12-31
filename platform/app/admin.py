"""
Amministrazione: account, sessione e instradamento delle pagine.

Serve a una cosa concreta: **governare la piattaforma senza leggere un log**.
Finora il codice di accoppiamento andava letto dal terminale del server e
ricopiato a mano — funziona finché c'è uno sviluppatore con un terminale
aperto, e non funziona per nessun altro.

L'HTML sta in [pagine.py]. Qui restano sessione, autorizzazione e le rotte.

Niente framework di sessione: un dizionario di token. Su una LAN domestica con
un amministratore basta, e resta leggibile da chi studia il progetto.
"""

from __future__ import annotations

import json
import logging
import secrets
import sqlite3
import time
from urllib.parse import quote

from fastapi import APIRouter, Cookie, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

from . import (agent, capacita, compiti, cronaca, esecuzione, mcp, pagine, pianta,
               posta, spesa, store)

log = logging.getLogger("domusmind.admin")
router = APIRouter(tags=["amministrazione"])

COOKIE = "domusmind_admin"
DURATA_SESSIONE_S = 8 * 3600

# token → scadenza. In memoria: un riavvio della piattaforma richiede di
# rientrare, il che va benissimo.
_sessioni: dict[str, float] = {}


# ── sessione ───────────────────────────────────────────────────────────────

def _apri_sessione() -> str:
    token = secrets.token_urlsafe(32)
    _sessioni[token] = time.monotonic() + DURATA_SESSIONE_S
    return token


def sessione_valida(token: str | None) -> bool:
    if not token:
        return False
    scadenza = _sessioni.get(token)
    if scadenza is None:
        return False
    if time.monotonic() > scadenza:
        _sessioni.pop(token, None)
        return False
    return True


def richiedi_admin(domusmind_admin: str | None = Cookie(default=None)) -> None:
    """
    Dipendenza per gli endpoint di gestione in JSON.

    Non protegge gli endpoint dei dispositivi, che hanno la propria API key:
    sono due popoli diversi con due credenziali diverse.
    """
    if not sessione_valida(domusmind_admin):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Serve una sessione di amministrazione",
        )


def _al_login() -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


# ── accesso ────────────────────────────────────────────────────────────────

@router.get("/login", response_class=HTMLResponse)
def pagina_login(errore: str | None = None) -> HTMLResponse:
    return HTMLResponse(pagine.login(errore))


@router.post("/login")
def esegui_login(username: str = Form(...), password: str = Form(...)) -> RedirectResponse:
    if not store.verifica_admin(username, password):
        log.warning("Accesso rifiutato per «%s»", username)
        return RedirectResponse("/login?errore=1", status_code=303)

    risposta = RedirectResponse("/", status_code=303)
    risposta.set_cookie(COOKIE, _apri_sessione(), httponly=True, samesite="strict")
    log.info("Amministratore collegato: %s", username)
    return risposta


@router.post("/logout")
def logout(domusmind_admin: str | None = Cookie(default=None)) -> RedirectResponse:
    _sessioni.pop(domusmind_admin or "", None)
    risposta = _al_login()
    risposta.delete_cookie(COOKIE)
    return risposta


# ── pagine ─────────────────────────────────────────────────────────────────

@router.get("/", response_class=HTMLResponse)
def panoramica(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(
        pagine.panoramica(
            dispositivi=store.elenco_dispositivi(),
            interazioni=store.ultime_interazioni(8),
            totale_interazioni=store.conta_interazioni(),
            modello=agent.stato_modello(),
        )
    )


@router.get("/dispositivi", response_class=HTMLResponse)
def dispositivi(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(pagine.elenco_dispositivi(store.elenco_dispositivi()))


@router.get("/dispositivi/{device_id}", response_class=HTMLResponse)
def scheda(device_id: str, errore: str | None = None,
           domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()

    dispositivo = store.dispositivo(device_id)
    if dispositivo is None:
        raise HTTPException(status_code=404, detail="Dispositivo sconosciuto")

    return HTMLResponse(
        pagine.scheda_dispositivo(
            dispositivo,
            store.ultime_interazioni(25, device_id=device_id),
            store.ultime_immagini(8, device_id=device_id),
            store.eventi(15, device_id=device_id),
            store.stato_corrente(device_id),
            store.cosa_sparirebbe(device_id),
            errore,
        )
    )


@router.post("/dispositivi/{device_id}/revoca")
def revoca(device_id: str, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.revoca_chiave(device_id)
    log.warning("Chiave revocata per %s: dovrà riaccoppiarsi", device_id)
    return RedirectResponse(f"/dispositivi/{device_id}", status_code=303)


@router.post("/dispositivi/{device_id}/elimina")
def elimina_dispositivo(
    device_id: str,
    conferma: str = Form(default=""),
    domusmind_admin: str | None = Cookie(default=None),
):
    """
    Toglie di mezzo un dispositivo che non serve più.

    **Si scrive l'identificativo per confermare.** Non è un fastidio
    cerimoniale: un pulsante «elimina» accanto a «revoca chiave» si preme per
    sbaglio, e qui non c'è un cestino da cui ripescare — se ne vanno gli
    eventi, le fotografie e le conversazioni di quel dispositivo. Ricopiare il
    nome costa cinque secondi e li costa **solo a chi sta cancellando**.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()

    dispositivo = store.dispositivo(device_id)
    if dispositivo is None:
        return RedirectResponse("/dispositivi", status_code=303)

    # `strip()` e non uguaglianza secca: gli spazi di un copia-incolla non
    # sono un ostacolo che valga la pena mettere, perché chi li ha intorno ha
    # comunque riscritto l'identificativo. Le maiuscole invece contano: un
    # identificativo diverso è un dispositivo diverso.
    if conferma.strip() != device_id:
        return RedirectResponse(
            f"/dispositivi/{device_id}?errore="
            + quote("Per eliminare, riscrivi l'identificativo esatto."),
            status_code=303,
        )

    tolti = store.elimina_dispositivo(device_id)
    dettaglio = ", ".join(f"{n} {t}" for t, n in tolti.items()) or "niente"
    return RedirectResponse(
        "/dispositivi?avviso="
        + quote(f"«{dispositivo.get('name') or device_id}» eliminato: {dettaglio}."),
        status_code=303,
    )


@router.get("/immagini", response_class=HTMLResponse)
def galleria(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    # Il raggruppamento si fa qui, non con una query per dispositivo: le
    # immagini conservate sono al massimo qualche centinaio, e una sola
    # scansione costa meno di N interrogazioni al database.
    foto = store.ultime_immagini(200)
    per_dispositivo = [
        (d, [i for i in foto if i["device_id"] == d["device_id"]])
        for d in store.elenco_dispositivi()
    ]
    return HTMLResponse(
        pagine.immagini(
            [(d, f) for d, f in per_dispositivo if f], store.conta_immagini()
        )
    )


@router.post("/immagini/{id_immagine}/elimina")
def elimina_immagine(
    id_immagine: int,
    torna: str = Form("/immagini"),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if not store.elimina_immagine(id_immagine):
        raise HTTPException(status_code=404, detail="Immagine inesistente")
    log.info("Immagine %d eliminata dall'amministratore", id_immagine)
    # Si torna da dove si è arrivati: cancellare tre foto dalla scheda di un
    # robot senza essere sbalzati in galleria a ogni clic.
    destinazione = torna if torna.startswith("/") and "//" not in torna else "/immagini"
    return RedirectResponse(destinazione, status_code=303)


@router.get("/immagini/{id_immagine}.jpg")
def file_immagine(id_immagine: int, domusmind_admin: str | None = Cookie(default=None)):
    """
    Serve il JPEG dal disco, ma solo a chi è entrato.

    Sono fotografie dell'interno di una casa: che siano dietro autenticazione
    non è un dettaglio implementativo, è il punto (principio 2 delle specifiche).
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()

    riga = store.immagine(id_immagine)
    if riga is None:
        raise HTTPException(status_code=404, detail="Immagine inesistente")

    percorso = store.CARTELLA_IMMAGINI / riga["file"]
    if not percorso.exists():
        raise HTTPException(status_code=404, detail="File mancante sul disco")
    return FileResponse(percorso, media_type="image/jpeg")


@router.get("/conoscenza", response_class=HTMLResponse)
def conoscenza(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(
        pagine.conoscenza(store.note(), store.elenco_dispositivi(), store.luoghi())
    )


@router.post("/conoscenza")
def aggiungi_nota(
    titolo: str = Form(...),
    testo: str = Form(...),
    device_id: str = Form(""),
    dove: str = Form(""),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    # Il luogo arriva da un menu costruito sulla mappa, ma un POST si può
    # confezionare a mano: uno che non esiste produrrebbe una nota che non si
    # attiva mai e non lo dice.
    if dove and not store.luogo_noto(dove):
        return RedirectResponse("/conoscenza", status_code=303)
    store.aggiungi_nota(titolo, testo, device_id or None, dove or None)
    log.info("Nota aggiunta: %s%s", titolo, f" (in {dove})" if dove else "")
    return RedirectResponse("/conoscenza", status_code=303)


@router.post("/conoscenza/{id_nota}/elimina")
def elimina_nota(id_nota: int, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if not store.elimina_nota(id_nota):
        raise HTTPException(status_code=404, detail="Nota inesistente")
    return RedirectResponse("/conoscenza", status_code=303)


# ── spesa ──────────────────────────────────────────────────────────────────
#
# Tre moduli che chiamano tre funzioni, e la ragione per cui qui non c'è
# nient'altro è che la logica sta tutta in `spesa.py`: la stessa che usa il
# server MCP quando il robot sente «segnati il latte». Se questa pagina avesse
# un'idea sua di cosa vuol dire «togliere», il giorno in cui le due idee
# divergono la lista comincerebbe a comportarsi in due modi diversi a seconda
# di chi la tocca, e nessuno dei due sarebbe sbagliato abbastanza da notarlo.

@router.get("/spesa", response_class=HTMLResponse)
def lista_spesa(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(pagine.spesa(spesa.leggi()))


@router.post("/spesa/aggiungi")
def spesa_aggiungi(
    cose: str = Form(...),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    # Una riga sola che può contenere più cose: «latte, pane, uova». Separarle
    # qui e non nel modulo perché è una convenzione di *questo* modulo di
    # inserimento, non della lista.
    spesa.aggiungi([p.strip() for p in cose.split(",") if p.strip()])
    return RedirectResponse("/spesa", status_code=303)


@router.post("/spesa/togli")
def spesa_togli(
    cosa: str = Form(...),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    spesa.togli([cosa])
    return RedirectResponse("/spesa", status_code=303)


@router.post("/spesa/svuota")
def spesa_svuota(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    quante = spesa.svuota()
    log.info("Lista della spesa svuotata: %d voci", quante)
    return RedirectResponse("/spesa", status_code=303)


def _incompatibile(id_piano: int, device_id: str) -> str | None:
    """
    Perché questo dispositivo non può eseguire questo piano, o niente.

    I due menu — quale piano, su quale dispositivo — non si filtrano a vicenda
    senza JavaScript, quindi la coppia sbagliata si può ancora scegliere. Fermarla
    qui vuol dire dirlo **adesso**, invece che alle tre di notte in una colonna
    che nessuno guarda.
    """
    piano = store.piano(id_piano)
    if piano is None:
        return "piano inesistente"
    passi = json.loads(piano["passi"])
    if compiti.puo_eseguire(device_id, passi):
        return None
    manifest = store.leggi_manifest(device_id) or {}
    sue = {c["name"] for c in manifest.get("capabilities", [])}
    mancanti = sorted(compiti.capacita_richieste(passi) - sue)
    nome = (store.dispositivo(device_id) or {}).get("name") or device_id
    return (f"«{nome}» non può eseguire «{piano['nome']}»: "
            f"non sa fare {', '.join(mancanti)}")


@router.get("/programmazione", response_class=HTMLResponse)
def programmazione(errore: str | None = None, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(
        pagine.programmazione(
            store.piani(), store.compiti(), store.elenco_dispositivi(), errore
        )
    )


def _programmazione_con_bozza(id_piano: int | None, nome: str, descrizione: str,
                              passi: str, errore: str) -> HTMLResponse:
    """
    La pagina rimostrata con dentro il testo appena rifiutato.

    Le altre rotte della piattaforma rispondono con un redirect e l'errore nella
    query — qui no, e per un motivo concreto: un piano è **testo scritto a
    mano**, e rimandare a una pagina pulita vorrebbe dire buttarlo via per una
    virgola fuori posto. Rispondere con la pagina costa un `POST` che si può
    ripetere premendo aggiorna, il che al massimo rifà lo stesso errore.
    """
    return HTMLResponse(
        pagine.programmazione(
            store.piani(), store.compiti(), store.elenco_dispositivi(),
            errore,
            {"id": id_piano, "nome": nome, "descrizione": descrizione,
             "passi": passi, "errore": errore},
        ),
        status_code=422,
    )


@router.post("/programmazione/piani")
def nuovo_piano(
    nome: str = Form(...),
    passi: str = Form(...),
    descrizione: str = Form(""),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()

    lista, motivo = compiti.leggi_passi(passi)
    if motivo:
        return _programmazione_con_bozza(None, nome, descrizione, passi, motivo)

    try:
        store.salva_piano(nome, descrizione, lista)
    except sqlite3.IntegrityError:
        return _programmazione_con_bozza(
            None, nome, descrizione, passi, f"esiste già un piano di nome «{nome}»"
        )
    log.info("Piano salvato: %s (%d passi)", nome, len(lista))
    return RedirectResponse("/programmazione", status_code=303)


@router.post("/programmazione/piani/{id_piano}/modifica")
def modifica_piano(
    id_piano: int,
    nome: str = Form(...),
    passi: str = Form(...),
    descrizione: str = Form(""),
    domusmind_admin: str | None = Cookie(default=None),
):
    """
    Riscrive un piano che c'è già, tenendo il suo numero.

    Prima si poteva solo cancellare e riscrivere, e cancellare porta via i
    compiti programmati sopra quel piano: correggere una parola costava la
    sveglia delle otto. È per questo che serviva.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if store.piano(id_piano) is None:
        raise HTTPException(status_code=404, detail="Piano inesistente")

    lista, motivo = compiti.leggi_passi(passi)
    if motivo:
        return _programmazione_con_bozza(id_piano, nome, descrizione, passi, motivo)

    try:
        store.aggiorna_piano(id_piano, nome, descrizione, lista)
    except sqlite3.IntegrityError:
        return _programmazione_con_bozza(
            id_piano, nome, descrizione, passi,
            f"esiste già un altro piano di nome «{nome}»",
        )
    log.info("Piano %s modificato: %s (%d passi)", id_piano, nome, len(lista))
    return RedirectResponse("/programmazione", status_code=303)


@router.post("/programmazione/piani/{id_piano}/esegui")
def esegui_subito(
    id_piano: int,
    device_id: str = Form(...),
    domusmind_admin: str | None = Cookie(default=None),
):
    """
    Fa eseguire un piano adesso, senza aspettare un orario.

    Serve a provare un piano appena scritto — e serve davvero, perché per un
    dispositivo senza voce come una telecamera **non c'è nessun altro modo** di
    chiedergli qualcosa: nessuno può parlargli. Parte al battito successivo,
    quindi entro venti secondi.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if store.piano(id_piano) is None:
        raise HTTPException(status_code=404, detail="Piano inesistente")
    motivo = _incompatibile(id_piano, device_id)
    if motivo:
        return RedirectResponse(f"/programmazione?errore={quote(motivo)}", status_code=303)
    store.accoda_subito(device_id, id_piano)
    log.info("Esecuzione a mano: piano %s su %s", id_piano, device_id)
    return RedirectResponse("/programmazione", status_code=303)


@router.post("/programmazione/piani/{id_piano}/elimina")
def elimina_piano(id_piano: int, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.elimina_piano(id_piano)
    return RedirectResponse("/programmazione", status_code=303)


@router.post("/programmazione/compiti")
def nuovo_compito(
    plan_id: int = Form(...),
    device_id: str = Form(...),
    ora: str = Form(...),
    giorni: list[str] = Form(default=[]),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()

    # Un compito senza giorni non partirebbe mai, e nella pagina sembrerebbe
    # attivo: è il tipo di silenzio che fa dubitare di tutto il sistema.
    if not giorni:
        return RedirectResponse(
            f"/programmazione?errore={quote('scegli almeno un giorno')}", status_code=303
        )
    try:
        ore, minuti = (int(pezzo) for pezzo in ora.split(":"))
        if not (0 <= ore < 24 and 0 <= minuti < 60):
            raise ValueError
    except ValueError:
        return RedirectResponse(
            f"/programmazione?errore={quote(f'ora non valida: {ora}')}", status_code=303
        )

    motivo = _incompatibile(plan_id, device_id)
    if motivo:
        return RedirectResponse(f"/programmazione?errore={quote(motivo)}", status_code=303)

    store.salva_compito(plan_id, device_id, f"{ore:02d}:{minuti:02d}", "".join(sorted(giorni)))
    log.info("Compito programmato: piano %s su %s alle %s", plan_id, device_id, ora)
    return RedirectResponse("/programmazione", status_code=303)


@router.post("/programmazione/compiti/{id_compito}/commuta")
def commuta_compito(id_compito: int, domusmind_admin: str | None = Cookie(default=None)):
    """
    Sospende o riattiva un compito, come si fa da sempre con le regole.

    Prima l'unico gesto era cancellare, e cancellare per far tacere qualcosa
    una settimana vuol dire riscriverla a memoria dopo — orario, giorni, piano.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.commuta_compito(id_compito)
    return RedirectResponse("/programmazione", status_code=303)


@router.post("/programmazione/compiti/{id_compito}/elimina")
def elimina_compito(id_compito: int, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.elimina_compito(id_compito)
    return RedirectResponse("/programmazione", status_code=303)


@router.get("/regole", response_class=HTMLResponse)
def elenco_regole(errore: str | None = None, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(
        pagine.regole(store.regole(), store.piani(), store.elenco_dispositivi(), errore)
    )


@router.post("/regole")
def nuova_regola(
    nome: str = Form(...),
    tipo: str = Form(...),
    plan_id: int = Form(...),
    su_device: str = Form(...),
    evento: str = Form(""),
    da_device: str = Form(""),
    ora_da: str = Form(""),
    ora_a: str = Form(""),
    pausa_minuti: int = Form(10),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()

    # Una regola su un evento senza il nome dell'evento non scatterebbe mai, e
    # nell'elenco sembrerebbe attiva: è il tipo di silenzio che fa dubitare di
    # tutto il sistema.
    if tipo == "evento" and not evento.strip():
        return RedirectResponse(
            f"/regole?errore={quote('serve il nome dell evento')}", status_code=303
        )
    if bool(ora_da.strip()) != bool(ora_a.strip()):
        return RedirectResponse(
            f"/regole?errore={quote('la fascia oraria vuole due orari, o nessuno')}",
            status_code=303,
        )

    store.salva_regola({
        "nome": nome.strip(),
        "tipo": tipo,
        "da_device": da_device.strip() or None,
        "evento": evento.strip() or None,
        "ora_da": ora_da.strip() or None,
        "ora_a": ora_a.strip() or None,
        "pausa_minuti": max(0, pausa_minuti),
        "plan_id": plan_id,
        "su_device": su_device,
    })
    log.info("Regola creata: %s", nome)
    return RedirectResponse("/regole", status_code=303)


@router.post("/regole/{id_regola}/commuta")
def commuta_regola(id_regola: int, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.commuta_regola(id_regola)
    return RedirectResponse("/regole", status_code=303)


@router.post("/regole/{id_regola}/elimina")
def elimina_regola(id_regola: int, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.elimina_regola(id_regola)
    return RedirectResponse("/regole", status_code=303)


@router.get("/attivita", response_class=HTMLResponse)
def attivita(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(
        pagine.attivita(store.ultime_interazioni(120), store.conta_interazioni(),
                        esecuzione.in_corso())
    )


@router.post("/attivita/ferma")
def ferma_piano(session_id: str = Form(...),
                domusmind_admin: str | None = Cookie(default=None)):
    """
    **L'interruttore.** Senza, un piano `sempre:` non si può usare.

    Un piano che si ricarica da sé gira finché qualcuno non lo ferma, e
    «qualcuno» deve poter essere una persona in casa davanti a una pagina web,
    non solo un riavvio della piattaforma.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()
    device_id = session_id.removeprefix("s-")
    fermato = esecuzione.ferma(session_id)
    # **Fermare vuol dire anche «non ricominciare».** Senza questa riga il
    # pulsante toglie il piano in corso e venti secondi dopo ne parte un altro,
    # perché in coda c'era un «esegui subito» premuto poco prima.
    in_coda = store.svuota_subito(device_id)
    store.segna_interrotto(fermato, "fermato dall'amministrazione")
    if fermato or in_coda:
        log.info("Piano fermato a mano: %s%s", session_id,
                 f" (e {in_coda} in attesa buttate via)" if in_coda else "")
        store.registra_evento(device_id, "piano_fermato", {
            "da": "amministrazione", "in_attesa_buttate": in_coda,
        })
    return RedirectResponse("/attivita", status_code=303)


#: Quanto può pesare un contenuto caricato. Non è un limite tecnico: è che
#: sotto c'è il disco del Mac di casa, e un video da un giga caricato per
#: sbaglio lo si scopre quando il disco è pieno.
LIMITE_CONTENUTO_BYTE = 300 * 1024 * 1024


def _secondi_validi(tipo: str, testo: str) -> int | None:
    """I secondi contano solo per le immagini: le altre finiscono da sole."""
    if tipo != "immagine":
        return None
    return max(1, min(600, int(testo))) if testo.strip().isdigit() else store.SECONDI_IMMAGINE


@router.get("/contenuti", response_class=HTMLResponse)
def elenco_contenuti(errore: str | None = None,
                     domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    return HTMLResponse(pagine.contenuti(store.contenuti(), store.luoghi(), errore))


def _contenuto_salvato(nome: str, tipo: str, url: str | None, dati: bytes | None,
                       nome_file: str | None, secondi: str, dove: str = "",
                       continuo: bool = False):
    if dove and not store.luogo_noto(dove):
        return RedirectResponse(
            f"/contenuti?errore={quote(f'«{dove}» non è sulla mappa')}", status_code=303)
    if tipo not in store.TIPI_CONTENUTO:
        return RedirectResponse(
            f"/contenuti?errore={quote(f'tipo sconosciuto: {tipo}')}", status_code=303)
    if not nome.strip():
        return RedirectResponse(
            f"/contenuti?errore={quote('serve un nome')}", status_code=303)
    try:
        store.salva_contenuto(nome, tipo, url, dati, nome_file,
                              _secondi_validi(tipo, secondi), dove or None,
                              continuo)
    except sqlite3.IntegrityError:
        return RedirectResponse(
            f"/contenuti?errore={quote(f'esiste già un contenuto di nome «{nome}»')}",
            status_code=303)
    log.info("Contenuto salvato: %s (%s)", nome, tipo)
    return RedirectResponse("/contenuti", status_code=303)


@router.post("/contenuti/carica")
async def carica_contenuto(
    nome: str = Form(...),
    tipo: str = Form(...),
    secondi: str = Form(""),
    dove: str = Form(""),
    file: UploadFile = File(...),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    dati = await file.read()
    if not dati:
        return RedirectResponse(
            f"/contenuti?errore={quote('il file è vuoto')}", status_code=303)
    if len(dati) > LIMITE_CONTENUTO_BYTE:
        return RedirectResponse(
            f"/contenuti?errore={quote(f'troppo grande: {len(dati) // (1024 * 1024)} MB')}",
            status_code=303)
    return _contenuto_salvato(nome, tipo, None, dati, file.filename, secondi, dove)


@router.post("/contenuti/collega")
def collega_contenuto(
    nome: str = Form(...),
    tipo: str = Form(...),
    url: str = Form(...),
    secondi: str = Form(""),
    dove: str = Form(""),
    # Una casella non spuntata **non viene inviata affatto** da un modulo HTML:
    # non arriva «false», non arriva niente. Il valore predefinito qui non è
    # pigrizia, è l'unico modo in cui il caso «non spuntata» esiste.
    continuo: str = Form(""),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if not url.startswith(("http://", "https://")):
        return RedirectResponse(
            f"/contenuti?errore={quote('l’indirizzo deve cominciare per http:// o https://')}",
            status_code=303)
    return _contenuto_salvato(nome, tipo, url.strip(), None, None, secondi, dove,
                              continuo=bool(continuo))


@router.post("/contenuti/{id_contenuto}/elimina")
def elimina_contenuto(id_contenuto: int,
                      domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if not store.elimina_contenuto(id_contenuto):
        raise HTTPException(status_code=404, detail="Contenuto inesistente")
    return RedirectResponse("/contenuti", status_code=303)


@router.get("/contenuti/{id_contenuto}/file")
def file_contenuto(id_contenuto: int,
                   domusmind_admin: str | None = Cookie(default=None)):
    """Lo stesso file che va al robot, per poter controllare cosa si è caricato."""
    if not sessione_valida(domusmind_admin):
        return _al_login()
    riga = store.contenuto(id_contenuto)
    if riga is None or not riga["file"]:
        raise HTTPException(status_code=404, detail="Contenuto inesistente")
    percorso = store.CARTELLA_CONTENUTI / riga["file"]
    if not percorso.exists():
        raise HTTPException(status_code=404, detail="Il file non c'è più")
    return FileResponse(percorso)


@router.post("/impostazioni/ambito")
def cambia_ambito(ambito: str = Form(...),
                  domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if not store.scrivi_ambito(ambito):
        raise HTTPException(status_code=400, detail=f"Ambito sconosciuto: {ambito}")
    store.registra_evento("piattaforma", "ambito_cambiato", {"valore": ambito})
    return RedirectResponse("/impostazioni", status_code=303)


@router.post("/impostazioni/cronaca")
def cambia_tipi_cronaca(tipi: list[str] = Form(default=[]),
                        domusmind_admin: str | None = Cookie(default=None)):
    """
    Quali eventi entrano nel riassunto.

    **Nessuna casella spuntata è una scelta valida**, e va salvata come tale: è
    l'unico modo di dire «non voglio niente» senza che si confonda con «non ho
    ancora deciso», che invece torna ai predefiniti.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()
    noti = set(cronaca.tipi_noti())
    cronaca.scrivi_tipi_scelti([t for t in tipi if t in noti])
    log.info("Riassunto: %d tipi di evento scelti", len(tipi))
    return RedirectResponse("/impostazioni", status_code=303)


#: Gli eventi che raccontano una caduta, dal principio alla fine.
#:
#: Ci sta dentro anche `rilevamento_incerto`, che non è una caduta ma è il
#: momento in cui la telecamera **non è riuscita a dire** se ce ne fosse una.
#: Chi guarda le cadute deve vedere anche quelle mancate, altrimenti legge una
#: notte tranquilla dove c'era una telecamera che vedeva a singhiozzo.
TIPI_CADUTA = ("person_on_floor", "person_recovered", "rilevamento_incerto")


def _tipi_della_vista(vista: str) -> tuple[str, ...] | None:
    """`None` vuol dire «tutti»: nessun filtro, non «nessun tipo»."""
    if vista == "cadute":
        return TIPI_CADUTA
    if vista == "conta":
        # **La stessa lista della cronaca**, non una seconda. Risponde già alla
        # domanda giusta — «c'è qualcosa che avrei dovuto sapere?» — e si
        # cambia da /impostazioni/cronaca: averne due vorrebbe dire due posti
        # dove dire la stessa cosa, e uno dei due resta indietro.
        return tuple(cronaca.tipi_scelti())
    return None


@router.get("/eventi", response_class=HTMLResponse)
def elenco_eventi(dispositivo: str | None = None, vista: str = "conta",
                  domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    tipi = _tipi_della_vista(vista)
    nascosti = store.tipi_nascosti()
    return HTMLResponse(
        pagine.eventi(
            store.eventi(200, device_id=dispositivo, tipi=tipi, esclusi=nascosti),
            store.conta_eventi(device_id=dispositivo, tipi=tipi, esclusi=nascosti),
            store.elenco_dispositivi(),
            dispositivo,
            vista,
            # Quanti ce ne sono **in tutto**, per poter dire «ne stai vedendo
            # 140 su 836» invece di lasciar credere che siano finiti.
            store.conta_eventi(device_id=dispositivo),
            nascosti,
        )
    )


@router.post("/eventi/nascondi")
def nascondi_tipo_evento(tipo: str = Form(...), torna: str = Form("/eventi"),
                         domusmind_admin: str | None = Cookie(default=None)):
    """
    «Questo tipo non voglio più vederlo.»

    **Non cancella niente**: l'evento resta nel registro e la pagina continua a
    dire quanti ne sta nascondendo. Serve contro il rumore che torna — nascondere
    `posizione` una volta vale anche per i duecento che arriveranno domani,
    mentre cancellare le righe di oggi non impedisce a quelle di domani di
    arrivare.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.nascondi_tipo(tipo)
    return RedirectResponse(torna, status_code=303)


@router.post("/eventi/mostra")
def mostra_tipo_evento(tipo: str = Form(...), torna: str = Form("/eventi"),
                       domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    store.mostra_tipo(tipo)
    return RedirectResponse(torna, status_code=303)


@router.get("/accoppiamento", response_class=HTMLResponse)
def accoppiamento(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    codice, scadenza = store.codice_pairing_valido()
    return HTMLResponse(pagine.accoppiamento(codice, scadenza))


@router.post("/accoppiamento/nuovo")
def codice_nuovo(domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    codice, _ = store.genera_codice_pairing()
    log.warning("Nuovo codice di accoppiamento emesso dall'amministratore: %s", codice)
    return RedirectResponse("/accoppiamento", status_code=303)


@router.get("/mappa/{device_id}.png", include_in_schema=False)
def mappa_png(device_id: str, domusmind_admin: str | None = Cookie(default=None)):
    """La griglia come immagine. Lo sfondo, non la pianta."""
    if not sessione_valida(domusmind_admin):
        return _al_login()
    dati = store.mappa(device_id)
    if dati is None:
        raise HTTPException(status_code=404, detail="Nessuna mappa per questo dispositivo")
    return Response(content=pianta.immagine(dati), media_type="image/png")


@router.get("/mappa", include_in_schema=False)
def pagina_mappa(domusmind_admin: str | None = Cookie(default=None)):
    """
    Le mappe ricevute dai dispositivi.

    Serve a una cosa sola, e va detto: **verificare che la mappa sia arrivata
    intera e che i punti cadano dove devono.** Non è la mappa di reparto di
    O.C.I.O. — quella è un altro progetto, con le stanze dichiarate sopra. Qui
    si guarda il dato grezzo, che è l'unico modo di sapere se il verso dell'asse
    Y è quello giusto.
    """
    if not sessione_valida(domusmind_admin):
        return _al_login()
    mappe = []
    for nota in store.mappe_note():
        dati = store.mappa(nota["device_id"])
        if dati:
            dati["device_id"] = nota["device_id"]
            dati["byte"] = nota["byte"]
            mappe.append(dati)
    return HTMLResponse(pagine.mappe(mappe))


@router.get("/impostazioni", response_class=HTMLResponse)
def impostazioni(errore: str | None = None, domusmind_admin: str | None = Cookie(default=None)):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    from .main import app  # importato qui per non creare un ciclo all'avvio

    pronta, motivo = posta.configurata()
    return HTMLResponse(
        pagine.impostazioni(
            errore, app.version, agent.MODELLO, agent.BASE_URL,
            posta={
                "pronta": pronta,
                "motivo": motivo,
                "inviate_oggi": store.email_inviate_oggi(),
                "mittente": posta.utente(),
                **{
                    chiave: store.impostazione(chiave)
                    for chiave in ("smtp_server", "smtp_porta", "smtp_destinatari")
                },
            },
            capacita_piattaforma=capacita.tutte(),
            tipi_noti=cronaca.tipi_noti(),
            tipi_scelti=cronaca.tipi_scelti(),
            server_mcp=mcp.elenco_server(),
            ambito=store.ambito(),
        )
    )


@router.post("/impostazioni/posta")
def salva_posta(
    smtp_server: str = Form(""),
    smtp_porta: str = Form("587"),
    smtp_destinatari: str = Form(""),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    for chiave, valore in (
        ("smtp_server", smtp_server), ("smtp_porta", smtp_porta),
        ("smtp_destinatari", smtp_destinatari),
    ):
        store.scrivi_impostazione(chiave, valore.strip())
    log.info("Impostazioni della posta aggiornate")
    return RedirectResponse("/impostazioni", status_code=303)


@router.post("/impostazioni/password")
def cambia_password(
    password: str = Form(...),
    conferma: str = Form(...),
    domusmind_admin: str | None = Cookie(default=None),
):
    if not sessione_valida(domusmind_admin):
        return _al_login()
    if len(password) < 8 or password != conferma:
        return RedirectResponse("/impostazioni?errore=1", status_code=303)
    store.crea_admin("admin", password)
    log.info("Password dell'amministratore cambiata")
    return RedirectResponse("/impostazioni", status_code=303)
