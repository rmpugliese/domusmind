"""
Le capacità della **piattaforma**: cose che nessun dispositivo sa fare.

Un robot cammina e fotografa, una telecamera guarda. Mandare un messaggio a
un familiare non è di nessuno dei due — è di chi sta in mezzo. Dichiararle qui,
nella stessa forma di un manifest di dispositivo, fa sì che un piano possa
mescolarle liberamente:

    goto_location: ingresso     ← il robot
    capture_image               ← il robot
    send_email: guarda qui      ← la piattaforma

Chi esegue si decide dal nome del passo, senza sintassi in più.

**Non finiscono negli strumenti dell'LLM**, e non è una dimenticanza. Un
modello locale che durante una chiacchierata decide di scrivere a qualcuno è un
rischio che non vale la pena correre: queste capacità sono disponibili ai piani,
che li scrive una persona, non alla voce.

Un passo della piattaforma **non blocca il piano**: parte e si va avanti. Un
invio di posta può metterci qualche secondo, e il robot non deve restare fermo
ad aspettare un messaggio che non lo riguarda.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from typing import Any

from . import mcp, posta, store, telegramma

log = logging.getLogger("domusmind.capacita")

CAPACITA: list[dict[str, Any]] = [
    {
        "name": "send_email",
        "description": (
            "Manda un avviso per email, con allegata l'ultima fotografia "
            "scattata durante questo piano se ce n'è una, e in fondo la "
            "risposta che la persona ha dato se durante il piano le è stata "
            "fatta una domanda."
        ),
        "category": "notification",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Il testo del messaggio",
                }
            },
            "required": ["text"],
        },
    },
    {
        "name": "manda_telegram",
        "description": (
            "Manda un avviso su Telegram, con allegata l'ultima fotografia "
            "scattata durante questo piano se ce n'è una, e in fondo la "
            "risposta che la persona ha dato se durante il piano le è stata "
            "fatta una domanda. Arriva subito sul telefono, al contrario di "
            "una email."
        ),
        "category": "notification",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {
                    "type": "string",
                    "description": "Il testo del messaggio",
                }
            },
            "required": ["text"],
        },
    },
    {
        "name": "manda_riassunto",
        "description": (
            "Manda per email il riassunto di quello che i dispositivi hanno "
            "segnalato in un periodo, con allegate le fotografie scattate in "
            "quello stesso periodo, da qualunque dispositivo vengano."
        ),
        "category": "notification",
        "parameters": {
            "type": "object",
            "properties": {
                "periodo": {
                    "type": "string",
                    "enum": ["stanotte", "oggi", "ieri", "ultima ora"],
                    "description": "Di quale intervallo raccontare",
                }
            },
            "required": ["periodo"],
        },
    },
    {
        "name": "manda_foto",
        "description": (
            "Manda per email l'ultima fotografia disponibile di un dispositivo, "
            "con scritto da chi e di quando è. Serve quando si vuole guardare "
            "un posto preciso, e non tutto quello che è successo."
        ),
        "category": "notification",
        "parameters": {
            "type": "object",
            "properties": {
                "dispositivo": {
                    "type": "string",
                    "description": "Il nome del dispositivo di cui mandare la foto",
                }
            },
            "required": ["dispositivo"],
        },
    },
    {
        "name": "imposta_ambito",
        "description": (
            "Cambia come si comporta la conoscenza legata a un luogo: "
            "«globale» la rende disponibile ovunque, «locale» solo nel posto "
            "a cui appartiene. Resta così finché non lo si cambia di nuovo."
        ),
        "category": "configuration",
        "parameters": {
            "type": "object",
            "properties": {
                "valore": {
                    "type": "string",
                    "enum": list(store.AMBITI),
                    "description": "globale oppure locale",
                }
            },
            "required": ["valore"],
        },
    },
]

#: Le capacità che la piattaforma **riscrive** invece di eseguire.
#:
#: Sono un terzo tipo, accanto a quelle del dispositivo e a quelle della
#: piattaforma: non le esegue nessuno: al momento di consegnare il passo, la
#: piattaforma le trasforma in un passo del dispositivo. `torna_indietro`
#: diventa `goto_location` con la stanza da cui il piano è partito.
#:
#: Stanno fuori da [NOMI_RISERVATI] proprio per questo: se ci fossero dentro,
#: `_consegna` le farebbe partire come passi della piattaforma — che non
#: bloccano e non muovono niente — e il robot non tornerebbe da nessuna parte.
RISCRITTE: list[dict[str, Any]] = [
    {
        "name": "chiedi_si_o_no",
        "description": (
            "Fa una domanda a cui si risponde sì o no, e lascia un verdetto su "
            "cui il piano può ramificare con «se si:», «se no:» e «se "
            "non_capito:». Se la risposta non è netta la domanda si ripete da "
            "sé, fino a tre volte in tutto."
        ),
        "category": "speech",
        "parameters": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "La domanda"},
            },
            "required": ["text"],
        },
        # Chi lo esegue davvero è il robot, con la sua `ask`: qui si dichiara
        # cosa serve avere per poterlo fare, così un piano che fa domande non
        # viene offerto a una telecamera.
        "diventa": "ask",
        "verdetti": ("si", "no", "non_capito"),
    },
    {
        "name": "informazioni_qui",
        "description": (
            "Chiede alla persona cosa vuole sapere e le risponde usando **solo "
            "la conoscenza del posto in cui il robot si trova adesso**, senza "
            "toccare l'ambito globale. Una domanda sola: un ciclo "
            "domanda-risposta costa una decina di secondi, e due di fila "
            "davanti a una persona in piedi sono troppi."
        ),
        "category": "speech",
        "parameters": {"type": "object", "properties": {}},
        "diventa": "ask",
    },
    {
        "name": "torna_indietro",
        "description": (
            "Riporta il robot dove si trovava quando il piano è cominciato. "
            "Serve a rendere un piano riusabile da qualunque stanza: «vai in "
            "cucina, fai questo, torna» funziona ovunque, invece di essere "
            "legato al posto in cui è stato scritto."
        ),
        "category": "movement",
        "parameters": {"type": "object", "properties": {}},
    },
]


#: I passi che **non fanno niente**: dicono all'esecutore come procedere.
#:
#: Non si scrivono e non si leggono come gli altri — nascono dalla compilazione
#: di `sempre:` e di `se <verdetto>:`, e tornano a essere indentazione quando il
#: piano si rimostra. Stanno qui perché `e_della_piattaforma` li riconosca: al
#: dispositivo non arrivano mai.
#:
#: Sono tre, e insieme fanno una cosa sola — **decidere quanti passi saltare**:
#:
#: * `_sempre` marca il piano che si ripete. Non è un salto all'indietro: è la
#:   coda che si ricarica quando si svuota, quindi l'esecutore resta la coda
#:   che è sempre stato.
#: * `_ramo` scarta i prossimi `salta` passi se l'ultimo verdetto non è il suo.
#: * `_salta` scarta i prossimi `quanti` passi sempre. Chiude un ramo preso: i
#:   fratelli che seguono non si guardano più.
#: * `_ricomincia` scarta tutto quello che resta del giro.
CONTROLLO = ("_sempre", "_ramo", "_salta", "_ricomincia")

#: I verdetti che un passo può lasciare dietro di sé, e su cui `se` ramifica.
#:
#: Tre e non due: **«non ho capito» è una risposta**, e un piano che davanti a
#: una persona confusa non sa che fare è un piano che si blocca in casa di
#: qualcuno. `nessuno` è il verdetto dell'attesa scaduta.
VERDETTI = ("si", "no", "non_capito", "qualcuno", "nessuno")


# I nomi qui sopra sono **riservati**. Un dispositivo che ne dichiarasse uno
# uguale creerebbe un'ambiguità su chi deve agire, e l'ambiguità in un sistema
# che muove cose in casa di qualcuno si paga cara: la capacità del dispositivo
# viene ignorata e la cosa viene scritta nel registro.
NOMI_RISERVATI = {c["name"] for c in CAPACITA} | set(CONTROLLO)


def tutte() -> list[dict[str, Any]]:
    """
    Le capacità della piattaforma: le proprie più quelle portate da MCP che
    **scrivono fuori**. Non ci stanno né quelle di lettura né quelle di ambito
    `casa`: vanno davanti al modello, non dentro un piano. Le prime perché il
    loro risultato serve a formulare una risposta; le seconde perché «aggiungi
    il latte» è una frase detta in cucina, e dentro un piano scritto a mano
    vorrebbe dire non averla (vedi i tre gradini in testa a `mcp.py`).
    """
    return _con_i_dispositivi(CAPACITA) + RISCRITTE + [
        {k: v for k, v in s.items() if k != "ambito"}
        for s in mcp.solo_per_i_piani()
    ]


def _con_i_dispositivi(elenco: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Riempie di valori ammessi i parametri che nominano un dispositivo.

    **Perché non è una costante.** L'elenco dei dispositivi cambia — se ne
    accoppia uno, se ne rinomina un altro — e un `enum` scritto a mano
    invecchierebbe in silenzio. Riempirlo qui vuol dire che `manda_foto: Ufficio
    postale` viene rifiutato **mentre lo si scrive**, con l'elenco di quelli che
    esistono, invece di essere salvato e fallire quando parte: la stessa
    disciplina di `goto_location`, che accetta solo le stanze che ci sono.
    """
    nomi = [d["name"] for d in store.elenco_dispositivi()]
    if not nomi:
        return elenco

    riempite = []
    for capacita_ in elenco:
        proprieta = capacita_.get("parameters", {}).get("properties", {})
        if "dispositivo" not in proprieta:
            riempite.append(capacita_)
            continue
        copia = json.loads(json.dumps(capacita_))
        copia["parameters"]["properties"]["dispositivo"]["enum"] = nomi
        riempite.append(copia)
    return riempite


def e_della_piattaforma(nome: str) -> bool:
    return nome in NOMI_RISERVATI or any(s["name"] == nome for s in mcp.strumenti())


def si_riscrive_in(nome: str) -> str | None:
    """
    Il nome con cui questa capacità arriva davvero al dispositivo, se è una di
    quelle che la piattaforma riscrive. `None` per tutte le altre.
    """
    for c in RISCRITTE:
        if c["name"] == nome:
            return c.get("diventa")
    return None


def come_arriva(passo: dict[str, Any], gia_chiesto: bool = False) -> dict[str, Any]:
    """
    Il passo **come lo riceverà il dispositivo**: nome del suo manifest e
    argomenti veri.

    Sta qui, in una funzione sola, perché la usano due posti che devono
    concordare: chi **valida** un piano contro il manifest e chi lo **consegna**.
    Se divergessero, un piano potrebbe superare il controllo e poi essere
    rifiutato dal robot quando parte — che per un piano che gira da solo vuol
    dire fallire di notte, senza nessuno davanti.

    `gia_chiesto` riguarda solo `chiedi_si_o_no`: alla seconda volta la domanda
    si premette con la ragione per cui si ripete, invece di ripeterla identica —
    che a una persona che ha già risposto suona come un robot rotto.
    """
    nome = passo["name"]
    argomenti = dict(passo.get("arguments") or {})
    diventa = si_riscrive_in(nome)
    if diventa is None:
        return {"name": nome, "arguments": argomenti}

    if nome == "chiedi_si_o_no":
        domanda = argomenti.get("text", "")
        if gia_chiesto:
            domanda = f"Scusa, non ho capito. Rispondi sì o no: {domanda}"
        return {"name": diventa, "arguments": {"text": domanda}}

    if nome == "informazioni_qui":
        return {"name": diventa, "arguments": {"text": DOMANDA_APERTA}}

    return {"name": diventa, "arguments": argomenti}


#: Quello che il robot chiede quando il piano dice «informazioni_qui».
#:
#: Corta di proposito: la persona è in piedi davanti a una macchina e sta per
#: dover formulare una domanda: una richiesta lunga fa dimenticare cosa si
#: voleva sapere.
DOMANDA_APERTA = "Cosa vuoi sapere?"


def e_di_controllo(nome: str) -> bool:
    """
    Un passo che governa la coda invece di fare qualcosa.

    Va distinto dalle altre capacità della piattaforma perché **non si esegue**:
    `esegui` lo lancerebbe in un thread suo, e un passo che decide quanti passi
    saltare deve agire prima che il prossimo venga consegnato, non in parallelo.
    """
    return nome in CONTROLLO


def togli_collisioni(capacita: list[dict[str, Any]], device_id: str) -> list[dict[str, Any]]:
    tenute = []
    for capacita_dispositivo in capacita:
        if e_della_piattaforma(capacita_dispositivo.get("name", "")):
            log.warning(
                "%s dichiara «%s», che è una capacità della piattaforma: ignorata",
                device_id, capacita_dispositivo["name"],
            )
            continue
        tenute.append(capacita_dispositivo)
    return tenute


def esegui(nome: str, argomenti: dict[str, Any], contesto: dict[str, Any]) -> None:
    """
    Esegue un passo della piattaforma, in un thread suo.

    Non restituisce un esito a chi chiama: il piano è già andato avanti. Ciò che
    succede finisce nel registro e, quando serve, fra gli eventi — che è dove lo
    si va a cercare quando ci si chiede perché un'email non è arrivata.
    """
    threading.Thread(
        target=_esegui_davvero, args=(nome, argomenti, contesto), daemon=True
    ).start()


def _esegui_davvero(nome: str, argomenti: dict[str, Any], contesto: dict[str, Any]) -> None:
    if mcp.esiste(nome):
        riuscito, dettaglio = mcp.esegui(nome, argomenti)
        store.registra_evento(
            contesto.get("device_id", "piattaforma"),
            "mcp_eseguito" if riuscito else "mcp_fallito",
            {"strumento": nome, "esito": dettaglio[:200]},
        )
        return

    if nome == "imposta_ambito":
        # **È un interruttore che resta**, come `start_detection` sulla OAK-D,
        # e per la stessa ragione: un impianto si mette in una modalità la
        # mattina e ci resta. Ma un interruttore che resta e non si vede è il
        # modo di ritrovarsi con un robot che ha smesso di sapere le cose senza
        # che nessuno se lo ricordi — per questo l'ambito compare in testa a
        # ogni pagina quando non è quello normale, e il cambio finisce fra gli
        # eventi.
        valore = argomenti.get("valore", "")
        riuscito = store.scrivi_ambito(valore)
        store.registra_evento(
            contesto.get("device_id", "piattaforma"),
            "ambito_cambiato" if riuscito else "ambito_rifiutato",
            {"valore": valore},
        )
        if not riuscito:
            log.warning("imposta_ambito: «%s» non è un ambito valido", valore)
        return

    if nome == "manda_riassunto":
        _manda_riassunto(argomenti.get("periodo", "stanotte"), contesto)
        return

    if nome == "manda_foto":
        _manda_foto(argomenti.get("dispositivo", ""), contesto)
        return

    if nome in CANALI:
        _manda_avviso(nome, argomenti, contesto)
        return

    log.error("Capacità di piattaforma non implementata: %s", nome)


#: I canali con cui la casa raggiunge una persona che non è lì.
#:
#: Per ogni nome: **il modulo** che sa spedire, e come si chiamano i due eventi.
#: Il resto — la fotografia del piano, la risposta della persona, la frase — è
#: uguale per tutti, e deve restare uguale: il giorno che un canale comincia a
#: comporre il messaggio a modo suo, due avvisi dello stesso fatto raccontano
#: due cose diverse a due persone diverse.
#:
#: **Il modulo, non la sua `invia`.** Scriverci dentro la funzione congelerebbe
#: qui quella che era all'avvio: chi la sostituisce dopo — un test, o un giorno
#: un finto canale per provare un piano senza mandare niente a nessuno — la
#: cambierebbe senza effetto, e senza che niente lo dica.
CANALI: dict[str, tuple[Any, str, str]] = {
    "send_email": (posta, "email_inviata", "email_non_inviata"),
    "manda_telegram": (telegramma, "telegram_inviato", "telegram_non_inviato"),
}


def _manda_avviso(nome: str, argomenti: dict[str, Any],
                  contesto: dict[str, Any]) -> None:
    """
    Compone l'avviso e lo consegna al canale che il passo ha scelto.

    Era il corpo di `send_email`, ed è diventato questo il giorno che i canali
    sono stati due. Niente è cambiato nel modo in cui il messaggio si forma: è
    **lo stesso messaggio**, spedito da un'altra parte.
    """
    canale, evento_sì, evento_no = CANALI[nome]

    immagine = None
    id_immagine = contesto.get("ultima_immagine")
    if id_immagine is not None:
        immagine = store.immagine(id_immagine)

    # Simmetrico alla fotografia: quello che il piano ha prodotto viaggia con
    # l'avviso, senza che chi lo scrive debba dirlo. Un «chiedi se sta bene»
    # seguito da un'email che non riporta la risposta sarebbe un avviso che
    # tace proprio la cosa per cui era stato chiesto.
    testo = argomenti.get("text", "")
    risposta = contesto.get("ultima_risposta")
    if risposta:
        testo = f"{testo}\n\nAlla domanda del robot ha risposto: «{risposta}»"

    riuscito, dettaglio = canale.invia(testo, immagine)
    store.registra_evento(
        contesto.get("device_id", "piattaforma"),
        evento_sì if riuscito else evento_no,
        {"dettaglio": dettaglio},
    )


def _manda_riassunto(periodo: str, contesto: dict[str, Any]) -> None:
    """
    Il riassunto di un periodo, per email, con le fotografie di quel periodo.

    **Compone e manda in un passo solo**, e non è una scorciatoia: le capacità
    della piattaforma partono ognuna in un thread suo e non bloccano il piano,
    quindi un «prepara il riassunto» seguito da un «manda l'email» sarebbe una
    corsa fra due passi — vinta a volte dall'uno e a volte dall'altro. Ciò che
    deve succedere in ordine deve succedere dentro lo stesso passo.

    Gli allegati sono **le fotografie scattate in quell'intervallo**, da
    qualunque dispositivo: è la richiesta di partenza — una mail sola con le
    immagini di più agenti — e la finestra temporale le tiene pertinenti da sé,
    senza dover scegliere un'età massima.
    """
    from . import cronaca, posta

    if periodo not in cronaca.PERIODI:
        log.warning("manda_riassunto: «%s» non è un periodo", periodo)
        periodo = "stanotte"

    racconto = cronaca.raccogli(periodo)
    testo = cronaca.in_parole(racconto)
    foto = _foto_fra(racconto.da, racconto.a)
    if foto:
        testo += (f"\n\n{len(foto)} fotografie allegate, "
                  f"con nel nome da chi e di quando sono.")

    riuscito, dettaglio = posta.invia(testo, foto)
    store.registra_evento(
        contesto.get("device_id", "piattaforma"),
        "email_inviata" if riuscito else "email_non_inviata",
        {"dettaglio": dettaglio, "periodo": periodo,
         "eventi": len(racconto.voci), "foto": len(foto)},
    )


def _manda_foto(dispositivo: str, contesto: dict[str, Any]) -> None:
    """
    L'ultima fotografia di un dispositivo, per email.

    **Anche se è vecchia**, con quanto è vecchia scritta nel messaggio e nel
    nome del file. È la scelta di chi usa questo sistema: meglio un'immagine
    datata di nessuna immagine, purché la data si veda. Il nome dell'allegato è
    il posto in cui si vede davvero, perché una mail di fretta si guarda dagli
    allegati.
    """
    from . import posta

    cercato = _normalizza(dispositivo)
    trovato = next(
        (d for d in store.elenco_dispositivi()
         if _normalizza(d["name"]) == cercato or d["device_id"] == dispositivo),
        None,
    )
    if trovato is None:
        log.warning("manda_foto: nessun dispositivo si chiama «%s»", dispositivo)
        store.registra_evento(
            contesto.get("device_id", "piattaforma"), "email_non_inviata",
            {"dettaglio": f"dispositivo sconosciuto: {dispositivo}"},
        )
        return

    ultime = store.ultime_immagini(1, device_id=trovato["device_id"])
    if not ultime:
        posta.invia(f"Da {trovato['name']} non c'è ancora nessuna fotografia.", None)
        return

    foto = ultime[0]
    riuscito, dettaglio = posta.invia(
        f"Ultima fotografia di {trovato['name']}, "
        f"scattata {_quanto_fa(foto.get('at'))}.",
        foto,
    )
    store.registra_evento(
        contesto.get("device_id", "piattaforma"),
        "email_inviata" if riuscito else "email_non_inviata",
        {"dettaglio": dettaglio, "da": trovato["name"]},
    )


def _foto_fra(da, a) -> list[dict[str, Any]]:
    """Le fotografie di un intervallo, dalla più vecchia alla più recente."""
    from datetime import timezone
    dentro = []
    for immagine in store.ultime_immagini(200):
        try:
            quando = datetime.fromisoformat(immagine["at"])
        except (ValueError, TypeError, KeyError):
            continue
        if da.astimezone(timezone.utc) <= quando <= a.astimezone(timezone.utc):
            dentro.append(immagine)
    return list(reversed(dentro))


def _quanto_fa(iso: str | None) -> str:
    """Quanto è vecchia, in parole. È la cosa che rende onesto l'allegato."""
    if not iso:
        return "in un momento imprecisato"
    try:
        quando = datetime.fromisoformat(iso).astimezone()
    except ValueError:
        return "in un momento imprecisato"
    minuti = int((datetime.now().astimezone() - quando).total_seconds() // 60)
    if minuti < 60:
        return f"{minuti} minuti fa ({quando.strftime('%H:%M')})"
    if minuti < 60 * 24:
        return f"{minuti // 60} ore fa ({quando.strftime('%H:%M')})"
    return f"{minuti // (60 * 24)} giorni fa ({quando.strftime('%d/%m alle %H:%M')})"


def _normalizza(testo: str) -> str:
    return " ".join((testo or "").lower().split())
