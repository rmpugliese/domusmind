"""
L'agente della OAK-D: un dispositivo che non ha voce, non ha schermo e non si
muove — e che proprio per questo mette alla prova l'architettura.

Il robot poteva mascherare un difetto di progetto: la piattaforma è nata insieme
a lui, e qualunque scorciatoia "tanto è il temi" sarebbe passata inosservata.
Questo processo no. Non ha una wake word con cui farsi sentire, non ha un
utente davanti, non chiama mai `/interact`. Se riesce ad accoppiarsi, a
dichiarare cosa sa fare e a ricevere ordini **senza che la piattaforma cambi di
una riga**, allora i dispositivi sono davvero intercambiabili dietro un
manifest. Altrimenti lo scopriamo adesso, che costa poco.

Il contratto è stato costruito **prima** della telecamera, di proposito: se si
fa il contrario, quando qualcosa non funziona non si sa se la colpa è del
protocollo o della USB.

Avvio la prima volta:
    python3 oakd/agente.py --endpoint http://192.168.1.33:8000 --codice XXXX-XXXX

Poi basta:
    python3 oakd/agente.py
"""

from __future__ import annotations

import argparse
import json
import logging
import secrets
import signal
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("oakd")

#: Il file di configurazione di chi non ne indica uno — cioè l'installazione
#: con una telecamera sola. Con più di una se ne passa uno per ciascuna:
#: stesso codice, identità separate.
#:
#: ⚠️ Vale **solo** come valore di `--configurazione`. `carica` e `salva` non
#: lo prendono come predefinito di proposito: un percorso predefinito giusto
#: per una telecamera su due è una trappola, e ci è già costato due volte la
#: configurazione della prima — sovrascritta da un salvataggio della seconda
#: che aveva dimenticato di dire dove scrivere. Chi salva deve dire dove.
CONFIGURAZIONE = Path(__file__).resolve().parent / "configurazione.json"

# Lo stesso intervallo del robot. Non è una coincidenza da mantenere per
# eleganza: è il tempo massimo entro cui un compito programmato parte, e avere
# due dispositivi con ritardi diversi renderebbe difficile spiegare perché uno
# risponde prima dell'altro.
INTERVALLO_BATTITO_S = 20.0

TIMEOUT_S = 5.0


# ── identità ───────────────────────────────────────────────────────────────

def carica(percorso: Path) -> dict[str, Any]:
    if percorso.exists():
        return json.loads(percorso.read_text())
    return {}


def salva(configurazione: dict[str, Any], percorso: Path) -> None:
    """
    Il percorso è obbligatorio. Vedi la nota su [CONFIGURAZIONE]: senza,
    chiunque dimentichi di passarlo scrive sopra la telecamera sbagliata.
    """
    percorso.write_text(json.dumps(configurazione, indent=2) + "\n")


def _apri_con_pazienza(info, tentativi: int):
    """
    Ci riprova, perché **il primo avvio dopo il collegamento è più lento**.

    Misurato il 26 agosto: la stessa scheda si apre in 2,2 secondi sei volte su
    sei, ma la prima volta dopo essere stata infilata nella USB ci ha messo 5,1
    secondi — e nell'agente quella prima volta è scaduta con
    `X_LINK_DEVICE_NOT_FOUND`. Il rilevamento è poi rimasto spento, e nessuno
    se ne sarebbe accorto fino alla prima caduta non vista.

    Un dispositivo che non si avvia una volta non è un dispositivo rotto. Uno
    che non si avvia tre volte di fila sì, e allora lo si dice.
    """
    import depthai as dai

    ultimo: Exception | None = None
    for tentativo in range(1, tentativi + 1):
        try:
            return dai.Device(info)
        except Exception as errore:                                  # noqa: BLE001
            ultimo = errore
            log.warning("Avvio della telecamera fallito (%d di %d): %s",
                        tentativo, tentativi, errore)
            time.sleep(PAUSA_FRA_TENTATIVI_S)
    raise RuntimeError(
        f"la telecamera non si avvia dopo {tentativi} tentativi: {ultimo}"
    )


def scegli_dispositivo(configurazione: dict[str, Any], tentativi: int = 3):
    """
    Apre **quella** telecamera, non la prima che si trova.

    Con una sola OAK-D `dai.Pipeline()` senza argomenti va benissimo. Con due,
    due processi si contendono la stessa e il secondo fallisce — o peggio, si
    scambiano di posto a ogni riavvio e per settimane gli eventi di una stanza
    finiscono attribuiti all'altra.

    Il seriale si **registra e si verifica**, non si deduce. Derivare il
    `device_id` dall'MxId sarebbe più pulito ma perderebbe l'accoppiamento
    della telecamera che c'è già; così invece l'identità resta quella, e uno
    scambio di cavi diventa un errore rumoroso invece di un dato sbagliato in
    silenzio.
    """
    import depthai as dai

    presenti = dai.Device.getAllAvailableDevices()
    if not presenti:
        raise RuntimeError("nessuna OAK-D collegata")

    voluto = configurazione.get("mx_id")
    if not voluto:
        # Prima accensione con questo file: si prende quella che c'è e la si
        # scrive, così dalla prossima volta è decisa.
        scelto = presenti[0]
        configurazione["mx_id"] = scelto.getDeviceId()
        log.info("Telecamera associata a questa configurazione: %s",
                 configurazione["mx_id"])
        return _apri_con_pazienza(scelto, tentativi)

    for dispositivo in presenti:
        if dispositivo.getDeviceId() == voluto:
            return _apri_con_pazienza(dispositivo, tentativi)

    raise RuntimeError(
        f"la telecamera {voluto} non è collegata. "
        f"Presenti: {', '.join(d.getDeviceId() for d in presenti)}. "
        f"Se hai cambiato scheda, togli «mx_id» dalla configurazione."
    )


def identificativo(configurazione: dict[str, Any], percorso: Path) -> str:
    """
    Un identificativo stabile, generato una volta e conservato su disco.

    Verrebbe naturale usare il numero di serie della OAK-D, come il robot usa il
    proprio. Meglio di no: **l'identità è quella dell'agente, non del pezzo di
    hardware**. Sostituire la telecamera con un'altra uguale non deve creare un
    dispositivo nuovo che perde la sua storia e le sue foto — e viceversa,
    spostare questa telecamera su un altro Mac non deve portarsi dietro
    l'identità di casa.
    """
    if "device_id" not in configurazione:
        configurazione["device_id"] = f"oakd-{secrets.token_hex(4)}"
        # **Il percorso va passato.** Senza, questa riga scrive sempre sul file
        # predefinito: accoppiando la seconda telecamera ha sovrascritto la
        # configurazione della prima — identità, chiave e taratura del
        # pavimento — mentre il file giusto restava vuoto. Un valore
        # predefinito comodo diventa un difetto il giorno in cui i file sono
        # due, e la funzione non aveva modo di accorgersene.
        salva(configurazione, percorso)
        log.info("Nuovo identificativo: %s", configurazione["device_id"])
    return configurazione["device_id"]


# ── manifest ───────────────────────────────────────────────────────────────

def cerca_persone_a_terra(configurazione: dict[str, Any]) -> bool:
    """
    Se questa telecamera deve accorgersi anche di chi è **a terra**, o solo di
    chi c'è.

    Due domande diverse costano due macchine diverse. La presenza la risolve la
    rete da sola; la caduta vuole la profondità, cioè le due OV9282, il nodo
    stereo e `SpatialDetectionNetwork` al posto di `DetectionNetwork` — e
    profondità e rete si contendono gli SHAVE del MyriadX, al punto che subpixel
    e disparità estesa sono già spenti per far stare il blob negli otto core.
    Dove la caduta non serve, **quei nodi non vengono proprio creati**.

    **Acceso se non si dice niente.** Un'installazione che sorveglia una persona
    non deve smettere di farlo perché qualcuno ha aggiornato il codice e il file
    di configurazione non nominava la cosa. Chi lo vuole spento lo scrive, e
    scrivendolo se ne assume la decisione:

        "rileva_persone_a_terra": false

    Spegnendolo cade tutto il grappolo, perché non regge niente altro: la
    taratura del pavimento, lo stato `pavimento_tarato`, e gli eventi
    `person_on_floor` e `person_recovered`. Il manifest smette di dichiararli,
    e questo è il punto: una telecamera che promette di vedere una caduta e non
    la vede è peggio di una che non lo promette.

    La `pendenza_pavimento` già misurata **resta nel file**, non si cancella:
    costa trenta secondi di persona che cammina, e il giorno che si riaccende
    è ancora buona.
    """
    return bool(configurazione.get("rileva_persone_a_terra", True))


def manifest(configurazione: dict[str, Any]) -> dict[str, Any]:
    """
    Cosa questo dispositivo dichiara di saper fare.

    Vale la stessa regola del robot: si dichiara solo ciò che l'esecutore sa
    davvero fare. Un manifest che promette più di quanto il dispositivo
    mantiene si traduce, alla prima regola, in una piattaforma che ordina
    qualcosa a un processo incapace di eseguirlo.

    Gli **eventi** sono la ragione per cui questo dispositivo esiste. Il temi
    non sa accorgersi di una presenza — `setDetectionModeOn()` sul launcher
    16405 non produce niente, verificato — e con lui era rimasta bloccata tutta
    la metà proattiva del sistema. Qui il rilevamento c'è, gira sul processore
    della telecamera, e il campo `events` del manifest, dichiarato e vuoto dal
    primo giorno, finalmente si riempie.

    Nota: la capacità si chiama `capture_image` **come sul robot**. Non è un
    dettaglio estetico — un piano scritto una volta può così essere programmato
    sull'uno o sull'altra senza riscriverlo, ed è il primo posto in cui si vede
    che i dispositivi sono davvero intercambiabili.

    Con `rileva_persone_a_terra` spento restano fuori la taratura, il suo stato
    e i due eventi della caduta: vedi [cerca_persone_a_terra].
    """
    a_terra = cerca_persone_a_terra(configurazione)
    return {
        "capabilities": [
            {
                "name": "start_detection",
                "description": "Accende il rilevamento di presenza: da quel momento la "
                               "telecamera segnala quando qualcuno entra o esce dal campo "
                               "visivo. Resta acceso finché non lo si ferma.",
                "category": "sensing",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "stop_detection",
                "description": "Spegne il rilevamento di presenza. La telecamera smette "
                               "di segnalare qualunque cosa.",
                "category": "sensing",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "capture_image",
                "description": "Scatta una fotografia di quello che la telecamera "
                               "inquadra e la invia alla piattaforma.",
                "category": "media",
                "parameters": {"type": "object", "properties": {}},
            },
            *([{
                "name": "tara_pavimento",
                "description": "Impara dove sta il pavimento in questa stanza. Per "
                               "mezzo minuto misura una persona che cammina IN PIEDI "
                               "nel campo visivo, poi calcola da sola la soglia sotto "
                               "la quale qualcuno è a terra. Va fatto una volta, "
                               "dopo aver montato la telecamera al suo posto: senza, "
                               "la telecamera usa una stima e può sbagliare.",
                "category": "sensing",
                "parameters": {"type": "object", "properties": {}},
            }] if a_terra else []),
        ],
        "context": {
            # Una telecamera fissa non ha una mappa, ma ha **un posto dove sta**.
            # È l'equivalente delle location del robot: serve a dare un senso a
            # «chi ha visto cosa» quando i dispositivi saranno più di uno.
            # Il posto dove sta questa telecamera, dalla sua configurazione.
            # Con due OAK-D in casa «la OAK-D ha visto qualcuno» non basta più:
            # serve sapere **quale stanza**. Ed è anche il campo che permette
            # alla conoscenza legata a un luogo di applicarsi ai suoi eventi.
            "locations": [configurazione["luogo"]] if configurazione.get("luogo") else [],
            "aliases": {},
            "media": [],
            "apps": [],
        },
        "state": [
            {
                "name": "detection_active",
                "description": "Se il rilevamento di presenza è acceso in questo momento.",
            },
            *([{
                # Una telecamera non tarata che sorveglia una stanza deve
                # **dirlo**. Se restasse implicito, il giorno in cui una caduta
                # non viene vista nessuno saprebbe che quella telecamera stava
                # usando la soglia di un'altra stanza.
                "name": "pavimento_tarato",
                "description": "Se la telecamera ha imparato dove sta il pavimento in "
                               "questa stanza. Se è falso usa una stima, e la "
                               "segnalazione di una persona a terra è meno affidabile.",
            }] if a_terra else []),
            {
                "name": "fotogrammi",
                "description": "Quante immagini la telecamera ha davvero analizzato da "
                               "quando è accesa. Fermo con il rilevamento acceso vuol "
                               "dire che non le arriva più niente.",
            },
            {
                "name": "flusso_fermo_da_s",
                "description": "Da quanti secondi non arriva un'immagine, con il "
                               "rilevamento acceso. Diverso da zero vuol dire che la "
                               "telecamera in questo momento non sta vedendo.",
            },
        ],
        "events": [
            {
                "name": "person_detected",
                "description": "Una persona è entrata nel campo visivo della telecamera.",
            },
            {
                "name": "person_lost",
                "description": "La persona non è più nel campo visivo.",
            },
            *([{
                "name": "person_on_floor",
                "description": "Qualcuno è a terra da almeno dieci secondi. **È una "
                               "postura, non un evento**: la telecamera riconosce una "
                               "persona distesa in basso, non la caduta. Va sempre "
                               "verificato da un essere umano — o dal robot, che può "
                               "andare a guardare e chiedere se va tutto bene. Porta "
                               "il numero di persone presenti: se ce n'è più di una, "
                               "con ogni probabilità qualcuno sta già aiutando.",
            },
            {
                "name": "person_recovered",
                "description": "Chi era a terra si è rialzato, o non è più visibile.",
            }] if a_terra else []),
        ],
    }


# ── protocollo ─────────────────────────────────────────────────────────────

def chiama(
    endpoint: str,
    percorso: str,
    corpo: dict[str, Any],
    chiave: str | None = None,
) -> dict[str, Any]:
    richiesta = urllib.request.Request(
        f"{endpoint.rstrip('/')}{percorso}",
        data=json.dumps(corpo).encode(),
        headers={"Content-Type": "application/json"},
    )
    if chiave:
        richiesta.add_header("Authorization", f"Bearer {chiave}")
    with urllib.request.urlopen(richiesta, timeout=TIMEOUT_S) as risposta:
        return json.loads(risposta.read())


def accoppia(configurazione: dict[str, Any], codice: str) -> None:
    risposta = chiama(
        configurazione["endpoint"],
        "/api/v1/devices/pair",
        {
            "device_id": configurazione["device_id"],
            "kind": "camera.oakd",
            "name": configurazione.get("nome") or "OAK-D",
            "pairing_code": codice,
        },
    )
    configurazione["api_key"] = risposta["api_key"]
    log.info("Accoppiato: chiave ricevuta e conservata")


def invia_manifest(configurazione: dict[str, Any]) -> None:
    risposta = chiama(
        configurazione["endpoint"],
        f"/api/v1/devices/{configurazione['device_id']}/manifest",
        manifest(configurazione),
        configurazione["api_key"],
    )
    log.info(
        "Manifest accettato: %s capacità, %s location",
        risposta.get("capabilities"), risposta.get("locations"),
    )


def battito(
    configurazione: dict[str, Any],
    occupato: bool,
    stato: dict[str, Any],
) -> dict[str, Any]:
    """
    L'unico modo in cui questo dispositivo può ricevere ordini.

    Non ha voce, non ha schermo, nessuno gli sta davanti: non esiste nessuno che
    possa svegliarlo. È la conferma retroattiva che il polling era la scelta
    giusta anche per il robot (SPECIFICHE §3.1) — qui non c'era alternativa.
    """
    return chiama(
        configurazione["endpoint"],
        "/api/v1/battito",
        {"device_id": configurazione["device_id"], "busy": occupato, "state": stato},
        configurazione["api_key"],
    )


# ── la telecamera ──────────────────────────────────────────────────────────

# La OAK-D arriva a 12 megapixel. Sul robot avevamo già misurato che sono
# un'esagerazione — pesano su rete e disco senza dare niente in più a un modello
# di visione. A 1080p il JPEG pesa un centinaio di kilobyte, misurato, ed è la
# telecamera stessa a codificarlo: nessun fotogramma grezzo attraversa la USB.
DIMENSIONE = (1920, 1080)

# Il modello gira **sul processore della telecamera**, non sul Mac. È la
# proprietà che rende questo dispositivo diverso dal robot: può dire «c'è una
# persona» senza che una sola immagine attraversi il cavo.
MODELLO = "yolov6-nano"
CLASSE_PERSONA = "person"

# Otto al secondo bastano per accorgersi che qualcuno è entrato in una stanza, e
# lasciano fiato al resto. Sessanta non servirebbero a niente: una persona non
# compare e sparisce in sedici millesimi.
FPS_RILEVAMENTO = 8.0

#: Le due mono sono OV9282 da 1280×800. Metà risoluzione basta per la
#: profondità di un corpo intero e costa la metà.
RISOLUZIONE_MONO = (640, 400)

CONFIDENZA_MINIMA = 0.6

#: La confidenza minima **per la caduta**, più bassa di quella della presenza.
#:
#: Non è un allentamento: è che le due domande hanno protezioni diverse. Un
#: riconoscimento incerto che diventa «c'è qualcuno» produce un falso subito,
#: e l'unica difesa sono le quattro conferme di fila. Un riconoscimento incerto
#: che diventa «qualcuno è a terra» deve invece passare altre due porte — stare
#: sotto il piano del pavimento, e restarci dieci secondi.
#:
#: E soprattutto: **YOLO è molto meno sicuro di una persona distesa**. Misurato
#: sulla sessione «a terra» — mediana 0,73 contro 0,94 di una in piedi, e 5°
#: percentile a 0,53. Con il filtro della presenza si sarebbe buttato via il
#: **20% dei fotogrammi** proprio nel caso che conta. La prima caduta vera è
#: passata con 0,69, a nove centesimi dalla soglia: funzionava per fortuna, non
#: per disegno, e di notte la fortuna sarebbe finita.
#:
#: Misurato il costo di scendere a 0,50: un solo falso in più su 959 campioni,
#: e la persistenza se lo mangia.
CONFIDENZA_MINIMA_CADUTA = 0.5

# I primi fotogrammi escono mentre l'esposizione si sta ancora assestando:
# vengono scuri o slavati. Se ne butta via qualcuno prima di tenere quello buono.
FOTOGRAMMI_DA_SCARTARE = 5

# Quanti fotogrammi di fila servono per dire «c'è» e quanti secondi di vuoto per
# dire «non c'è più».
#
# Non sono uguali di proposito. Comparire è un fatto netto: mezzo secondo di
# conferme basta a escludere un falso positivo. Sparire no — chi è nella stanza
# si gira, si china, viene coperto da una sedia — e dichiararlo troppo presto
# produrrebbe una raffica di "entrato/uscito" per una persona che non si è mai
# mossa da lì.
CONFERME_PER_PRESENZA = 4
SILENZIO_PER_ASSENZA_S = 4.0

TIMEOUT_INVIO_S = 20.0


# ── la persona a terra ─────────────────────────────────────────────────────
#
# Misurato il 21 agosto 2026 su 1.118 campioni e quattro sessioni — in piedi,
# a terra, seduto, e in piedi in fondo alla stanza fino a 6,4 metri. Il
# dettaglio sta in PIANO.md; qui bastano le conclusioni, perché ognuna di
# queste costanti è un numero che qualcuno potrebbe voler cambiare senza
# sapere da dove viene.

#: La pendenza del piano che approssima il pavimento visto dalla telecamera.
#:
#: **Non è una soglia in centimetri: è un piano.** Una soglia fissa funziona in
#: mezza stanza e si rompe in fondo, perché il centro del riquadro scende con
#: la distanza — da vicino la persona non ci sta nell'inquadratura e se ne vede
#: il busto, da lontano il corpo intero. Le due grandezze crescono con pendenze
#: diverse (`in piedi 0,145·Z`, `a terra 0,361·Z`), quindi il margine **cresce**
#: con la distanza e la regola giusta è proporzionale.
#:
#: Misurato: `Y ≥ 0,25·Z` vede il 100% delle cadute con lo 0,63% di campioni
#: isolati altrove, contro l'1,36% della soglia fissa a 80 cm.
#:
#: Vale per **questo montaggio**: la si ritara con `tara_pavimento`.
PENDENZA_PAVIMENTO = 0.25

#: Quanto a lungo la condizione deve durare prima di chiamarla caduta.
#:
#: È la differenza fra un sistema utile e uno che suona ogni sera: i campioni
#: isolati sopra il piano sono scarti di misura, e uno scarto non dura dieci
#: secondi.
#:
#: **Era venti, ed è sceso a dieci l'11 novembre 2026, per la demo.** Venti
#: secondi di persona a terra sono interminabili da guardare, e davanti a un
#: pubblico sembrano un guasto. Il prezzo è scritto qui perché non si perda:
#: chi si china a raccogliere qualcosa e ci mette più di dieci secondi adesso
#: fa scattare l'allarme, dove prima aveva il doppio del tempo. In una stanza
#: vera — dove la cosa suona di notte, da sola, e qualcuno si alza per andare
#: a vedere — venti era il numero giusto, ed è quello a cui tornare.
#:
#: Non si tocca da sola: `CAMPIONI_MINIMI_CADUTA` è tarato in proporzione a
#: questa finestra, e dimezzare l'una senza l'altra rende l'allarme più
#: difficile, non più pronto. Il perché sta nel commento lì sotto.
DURATA_PER_CADUTA_S = 10.0

#: Quante osservazioni deve contenere la finestra perché la quota valga.
#:
#: La rete gira a 8 fotogrammi al secondo, quindi dieci secondi con una persona
#: sempre in vista ne darebbero ottanta; distesa se ne riconoscono circa due su
#: tre, quindi una cinquantina. Venti è un quarto del massimo teorico: lascia
#: respiro a un riconoscimento a strappi e taglia fuori il caso in cui la
#: telecamera ha visto tre volte in dieci secondi.
#:
#: Serve perché la finestra si riempie **solo** dei fotogrammi in cui qualcuno
#: è stato visto: senza un minimo, tre osservazioni tutte sotto il piano fanno
#: quota 1,0 e la durata la mette la scadenza per età, non le prove.
#:
#: **Era quaranta, su una finestra di venti secondi.** Sceso a venti l'11
#: novembre 2026 insieme alla finestra, e non per simmetria: tenere quaranta
#: campioni su dieci secondi vorrebbe dire pretenderne quaranta su una
#: cinquantina possibili — il 73% invece del 40% di prima. Sarebbe diventato
#: *più* severo mentre lo si voleva più pronto, e un riconoscimento a strappi
#: non avrebbe più fatto scattare l'allarme: avrebbe fatto `rilevamento_incerto`
#: e basta. È il falso negativo sistematico di cui parla QUOTA_PER_CADUTA, in
#: un'altra veste.
CAMPIONI_MINIMI_CADUTA = 20

#: Quanta parte dei fotogrammi della finestra deve essere «sotto il piano».
#:
#: **Non tutti**, ed è la costante meno ovvia di questo file. Misurato: YOLO
#: riconosce una persona distesa in circa **due fotogrammi su tre** — 5,5 al
#: secondo contro gli 8,1 di una in piedi. È addestrato su persone in piedi, e
#: pretendere continuità produrrebbe un falso negativo *sistematico*, che si
#: manifesterebbe solo con qualcuno davvero a terra.
QUOTA_PER_CADUTA = 0.5

#: Quanto silenzio per dire che non c'è più nessuno a terra.
SILENZIO_PER_RIPRESA_S = 8.0

#: Ogni quanto ripetere l'allarme finché la persona resta a terra. Un evento
#: solo si perde se la piattaforma è ferma proprio in quel momento; uno ogni
#: dieci secondi diventa rumore. Due minuti è il passo di chi insiste con
#: garbo.
RIPETI_CADUTA_S = 120.0

#: Quanto dura una taratura, e quanti campioni servono perché valga.
#: Quanto si aspetta fra un tentativo di avvio e il successivo.
PAUSA_FRA_TENTATIVI_S = 3.0

DURATA_TARATURA_S = 30.0
CAMPIONI_MINIMI_TARATURA = 40

#: Quanto devono essere lontani fra loro il campione più vicino e quello più
#: lontano perché la retta voglia dire qualcosa.
#:
#: Una retta per l'origine su punti tutti alla stessa distanza è determinata da
#: quella distanza e basta: cambia di poco il fondo scala e la pendenza gira.
#: Il 26 agosto la seconda telecamera è stata tarata con 241 campioni **tutti
#: fra 61 e 104 cm**, e ne è uscito 0,155 contro lo 0,233 della prima — non
#: perché il montaggio fosse diverso, ma perché a un metro dell'inquadratura la
#: persona ci sta solo dal petto in su, e il centro di quel pezzo non sta dove
#: sta il centro di una persona intera.
#:
#: Duecento campioni non rimediano a mezzo metro di leva. E l'errore va nella
#: direzione peggiore: pendenza troppo bassa vuol dire pavimento troppo alto,
#: cioè cose in piedi scambiate per persone a terra.
SPAN_MINIMO_TARATURA_MM = 2000.0

#: Il margine fra la retta della persona in piedi e il piano del pavimento.
#:
#: Ricavato dalla stessa misura: qui «in piedi» sta su `0,145·Z` e il piano
#: buono è `0,25·Z`. La taratura misura la prima e somma questo.
#:
#: ⚠️ Confermato su **una stanza sola**. Se sulla seconda non torna, la
#: taratura dovrà misurare anche una persona a terra invece di dedurre.
MARGINE_SOTTO_LA_PERSONA = 0.105


class Telecamera:
    """
    Una sola pipeline, aperta per tutta la vita del processo.

    Non è un'ottimizzazione: **la telecamera non si può tenere aperta due
    volte**. Finché lo scatto era l'unica cosa che facevamo, aprire e chiudere a
    ogni foto andava bene; con il rilevamento continuo non è più possibile, e la
    stessa pipeline deve servire entrambi — le rilevazioni escono da una coda, i
    JPEG dall'altra.
    """

    def __init__(
        self,
        su_evento,
        configurazione: dict[str, Any],
        percorso: Path,
    ) -> None:
        self.su_evento = su_evento
        self.configurazione = configurazione
        self.percorso = percorso

        # **Quanto ha davvero guardato.** Le EZVIZ hanno questo contatore dal 26
        # agosto e la OAK-D no, ed è stata lei ad averne bisogno lo stesso
        # giorno: il collegamento USB è caduto per cinque secondi in mezzo a una
        # prova di caduta e nessuno l'ha saputo. «Rilevamento acceso» dice che
        # l'interruttore è su, non che dall'altra parte del cavo arrivi
        # qualcosa; per la telecamera che deve accorgersi di una persona a terra
        # è una differenza che si paga.
        self.analizzati = 0
        self._ultimo_pacchetto = 0.0
        self.attiva = False
        self._ultimo_jpeg: bytes | None = None
        self._blocco = threading.Lock()
        self._fermare = threading.Event()

        # Se questa telecamera cerca anche le persone a terra, o solo chi c'è.
        # Da qui dipende **la forma della pipeline**, non un filtro a valle:
        # vedi [cerca_persone_a_terra].
        self.a_terra_attivo: bool = cerca_persone_a_terra(configurazione)

        # La pendenza del piano del pavimento, tarata su **questa** stanza.
        # Finché non lo è, si usa quella misurata dove il sistema è nato: è una
        # stima ragionevole e onesta, e lo stato del battito dice a chiunque
        # guardi che questa telecamera non è ancora stata tarata.
        self.pendenza: float = configurazione.get("pendenza_pavimento", PENDENZA_PAVIMENTO)
        self.tarata: bool = "pendenza_pavimento" in configurazione
        self.taratura_in_corso: list[tuple[float, float]] | None = None
        self._taratura_fino_a = 0.0

    @property
    def flusso_fermo_da_s(self) -> float | None:
        """
        Da quanti secondi non arriva una rilevazione, con il rilevamento acceso.
        `None` se è spento: lì è giusto che non arrivi niente.
        """
        if not self.attiva or self._ultimo_pacchetto == 0.0:
            return None
        return round(time.monotonic() - self._ultimo_pacchetto, 1)

    # ── taratura ────────────────────────────────────────────────────────────

    def avvia_taratura(self) -> None:
        """
        Comincia a misurare una persona **in piedi** per mezzo minuto.

        La taratura è una capacità e non un file di configurazione, e la
        differenza è pratica: con una telecamera per stanza, l'alternativa
        sarebbe modificare un file su ogni macchina. Così invece si preme
        «Esegui ora» dalla stessa pagina da cui si vedono le telecamere, e chi
        installa cammina per la stanza mentre la telecamera impara.
        """
        self.taratura_in_corso = []
        self._taratura_fino_a = time.monotonic() + DURATA_TARATURA_S

    def _campiona_taratura(self, persone, adesso: float) -> None:
        for d in persone:
            punto = d.spatialCoordinates
            if punto.z > 0:
                self.taratura_in_corso.append((punto.z, punto.y))
        if adesso >= self._taratura_fino_a:
            self._chiudi_taratura()

    def _chiudi_taratura(self) -> None:
        """
        Dalla nuvola di punti alla pendenza: una retta ai minimi quadrati
        attraverso le posizioni della persona in piedi, e il piano del pavimento
        un po' più sotto.

        **Passa per l'origine di proposito.** Una retta con intercetta libera
        seguirebbe meglio i campioni ma non descriverebbe un piano che parte
        dalla telecamera, e con pochi punti tutti alla stessa distanza
        l'intercetta assorbe tutto lasciando una pendenza senza senso.
        """
        campioni = self.taratura_in_corso or []
        self.taratura_in_corso = None

        if len(campioni) < CAMPIONI_MINIMI_TARATURA:
            log.warning(
                "Taratura fallita: %d campioni su %d richiesti. "
                "Serve una persona in piedi, visibile per tutto il tempo.",
                len(campioni), CAMPIONI_MINIMI_TARATURA,
            )
            self.su_evento("taratura_fallita", {"campioni": len(campioni)})
            return

        vicino = min(z for z, _ in campioni)
        lontano = max(z for z, _ in campioni)
        if lontano - vicino < SPAN_MINIMO_TARATURA_MM:
            log.warning(
                "Taratura fallita: %d campioni ma tutti fra %.0f e %.0f cm. "
                "Serve camminare anche lontano, fino a tre o quattro metri: "
                "da vicino si vede solo il busto e la pendenza viene sbagliata "
                "per difetto.",
                len(campioni), vicino / 10, lontano / 10,
            )
            self.su_evento("taratura_fallita", {
                "campioni": len(campioni),
                "distanza_min_cm": round(vicino / 10),
                "distanza_max_cm": round(lontano / 10),
                "motivo": "campioni troppo ravvicinati",
            })
            return

        numeratore = sum(z * y for z, y in campioni)
        denominatore = sum(z * z for z, _ in campioni)
        if denominatore <= 0:
            log.warning("Taratura fallita: distanze non utilizzabili")
            self.su_evento("taratura_fallita", {"campioni": len(campioni)})
            return

        pendenza_persona = numeratore / denominatore
        self.pendenza = round(pendenza_persona + MARGINE_SOTTO_LA_PERSONA, 3)
        self.tarata = True

        self.configurazione["pendenza_pavimento"] = self.pendenza
        salva(self.configurazione, self.percorso)

        distanze = [z / 10 for z, _ in campioni]
        log.info(
            "Tarata: persona in piedi su %.3f·Z, piano del pavimento a %.3f·Z "
            "(%d campioni, da %.0f a %.0f cm)",
            pendenza_persona, self.pendenza, len(campioni),
            min(distanze), max(distanze),
        )
        self.su_evento("tarata", {
            "pendenza": self.pendenza,
            "campioni": len(campioni),
            "distanza_min_cm": round(min(distanze)),
            "distanza_max_cm": round(max(distanze)),
        })

    def accendi(self) -> None:
        """
        Fa partire il rilevamento. **Non parte da solo all'avvio, di proposito.**

        Una telecamera che comincia a guardare appena si accende il computer, e
        che riempie il registro di «persona rilevata» tutto il giorno, è una
        cosa che nessuno vuole in casa propria — né per la quantità di eventi né
        per quello che significa. Il rilevamento è un'azione che qualcuno
        decide: a mano dall'amministrazione, o programmata a un'ora.
        """
        if self.attiva:
            return
        self._fermare.clear()
        threading.Thread(target=self._ciclo, daemon=True).start()

    def spegni(self) -> None:
        self._fermare.set()

    def _costruisci_rete(self, dai, pipeline, camera):
        """
        La rete di rilevamento, nella forma che serve a questa telecamera.

        **Due pipeline diverse, non un filtro diverso.** Senza la caduta le due
        OV9282 e il nodo stereo non vengono creati affatto: niente profondità
        da calcolare, niente mappa da allineare, e gli SHAVE del MyriadX restano
        tutti alla rete. Sopra, dove si sceglie, c'è la ragione per cui vale la
        pena — [cerca_persone_a_terra].

        Le due forme stanno **una accanto all'altra di proposito**: è lo stesso
        modello, lo stesso fps, la stessa classe. Cambia solo da dove la rete
        prende le coordinate nello spazio, che è esattamente ciò che distingue
        le due domande.
        """
        modello = dai.NNModelDescription(MODELLO, platform="RVC2")

        if not self.a_terra_attivo:
            log.info("Rilevamento di sola presenza: nessuna profondità")
            return pipeline.create(dai.node.DetectionNetwork).build(
                camera, modello, fps=FPS_RILEVAMENTO,
            )

        # **La coppia stereo va collegata a mano su questa scheda.**
        #
        # `autoCreateCameras=True` fallisce con «does not have stereo
        # pair available»: su questa DM1098 è vuoto il campo dell'EEPROM
        # che *dichiara* la coppia. Ma le due OV9282 ci sono, su CAM_B e
        # CAM_C, e la calibrazione è completa — verificato: baseline
        # 7,5 cm, intrinseci ed estrinseci presenti. Mancava
        # l'etichetta, non l'hardware.
        sinistra = pipeline.create(dai.node.Camera).build(
            dai.CameraBoardSocket.CAM_B
        )
        destra = pipeline.create(dai.node.Camera).build(
            dai.CameraBoardSocket.CAM_C
        )
        stereo = pipeline.create(dai.node.StereoDepth).build(
            sinistra.requestOutput(RISOLUZIONE_MONO, fps=FPS_RILEVAMENTO),
            destra.requestOutput(RISOLUZIONE_MONO, fps=FPS_RILEVAMENTO),
        )
        # Il controllo sinistra-destra **resta acceso**: senza, la mappa
        # non si può allineare al fotogramma a colori, ed è lì che
        # vivono i riquadri. Senza allineamento si leggerebbe la
        # distanza di un punto vicino a quello giusto.
        #
        # Subpixel e disparità estesa invece si spengono: profondità e
        # rete si contendono gli SHAVE del MyriadX, e con la
        # configurazione ricca a yolov6-nano ne restano sette contro gli
        # otto che il suo blob richiede — la pipeline non parte affatto.
        # Servono ai bordi netti e alle distanze lunghe, non a dire se
        # una persona è sopra o sotto il piano del pavimento.
        stereo.setLeftRightCheck(True)
        stereo.setSubpixel(False)
        stereo.setExtendedDisparity(False)
        stereo.setDepthAlign(dai.CameraBoardSocket.CAM_A)

        # **Una rete sola, non due.** `SpatialDetectionNetwork` è la
        # stessa rete di rilevamento con le coordinate in aggiunta:
        # presenza e caduta escono dalla stessa inferenza, sullo stesso
        # fotogramma. Misurato: 8,1 rilevamenti al secondo, il pieno
        # degli otto richiesti, senza calo rispetto a prima.
        return pipeline.create(dai.node.SpatialDetectionNetwork).build(
            camera, stereo, modello, fps=FPS_RILEVAMENTO,
        )

    def _ciclo(self) -> None:
        import depthai as dai

        try:
            dispositivo = scegli_dispositivo(self.configurazione)
            # L'associazione appena decisa va scritta subito: se il processo
            # muore prima del prossimo salvataggio, al riavvio si riassocerebbe
            # alla prima telecamera trovata, che può essere l'altra.
            salva(self.configurazione, self.percorso)
            with dai.Pipeline(dispositivo) as pipeline:
                camera = pipeline.create(dai.node.Camera).build()
                rete = self._costruisci_rete(dai, pipeline, camera)
                etichette = rete.getClasses()
                rilevazioni = rete.out.createOutputQueue()

                codificatore = pipeline.create(dai.node.VideoEncoder)
                codificatore.setProfile(dai.VideoEncoderProperties.Profile.MJPEG)
                camera.requestOutput(DIMENSIONE, type=dai.ImgFrame.Type.NV12).link(
                    codificatore.input
                )
                fotogrammi = codificatore.bitstream.createOutputQueue(
                    maxSize=1, blocking=False
                )

                pipeline.start()
                self.attiva = True
                log.info(
                    "Rilevamento acceso: %s a %g fps, %d classi",
                    MODELLO, FPS_RILEVAMENTO, len(etichette),
                )
                try:
                    self._osserva(pipeline, rilevazioni, fotogrammi, etichette)
                finally:
                    # Chiusura ordinata, e non è un formalismo: uscendo dal
                    # blocco con la pipeline ancora in moto la OAK-D **va in
                    # crash** — misurato, con tanto di dump. `stop()` la ferma,
                    # `wait()` aspetta che abbia davvero finito.
                    pipeline.stop()
                    pipeline.wait()
        except Exception as errore:
            log.error("Rilevamento non disponibile: %s", errore)
        finally:
            self.attiva = False
            with self._blocco:
                self._ultimo_jpeg = None
            log.info("Rilevamento spento")

    def sotto_il_piano(self, rilevazione) -> bool:
        """
        Se questa persona è sotto il piano che approssima il pavimento.

        Tutta la regola sta in una moltiplicazione, ed è il punto: non c'è
        nessuna soglia da tarare a occhio, nessun rapporto fra i lati del
        riquadro, nessun secondo modello. C'è un piano nello spazio, e una
        persona che vi sta sotto.

        `z == 0` non è una misura vicina: è **l'assenza di misura**, quando la
        stereo non trova corrispondenza sul riquadro. Trattarla come «zero
        centimetri di distanza» farebbe risultare chiunque sotto il pavimento.
        """
        punto = rilevazione.spatialCoordinates
        if punto.z <= 0:
            return False
        return punto.y >= self.pendenza * punto.z

    def _osserva(self, pipeline, rilevazioni, fotogrammi, etichette) -> None:
        presente = False
        conferme = 0
        ultima_presenza = 0.0
        da_quando = 0.0

        # La finestra scorrevole della caduta: per ogni fotogramma con almeno
        # una persona, se ce n'era una sotto il piano e con che confidenza. Si
        # guarda la **quota**, non la continuità, perché una persona distesa
        # viene riconosciuta in circa due fotogrammi su tre.
        #
        # La confidenza sta qui dentro, e non la si va a rileggere dall'ultimo
        # fotogramma, perché l'allarme parla della finestra: vedi [_annuncia].
        finestra: deque[tuple[float, bool, float]] = deque()
        a_terra = False
        ultimo_allarme = 0.0
        ultimo_sotto = 0.0
        ultimo_lamento = 0.0

        while pipeline.isRunning() and not self._fermare.is_set():
            pacchetto = rilevazioni.tryGet()
            if pacchetto is None:
                time.sleep(0.02)
                continue
            self.analizzati += 1
            self._ultimo_pacchetto = time.monotonic()

            # Il JPEG più recente resta da parte: quando arriva l'ordine di
            # scattare non si apre niente, si prende quello che c'è già.
            fotogramma = fotogrammi.tryGet()
            if fotogramma is not None:
                with self._blocco:
                    self._ultimo_jpeg = bytes(fotogramma.getData())

            # Due liste dalla stessa inferenza, con due soglie di confidenza:
            # la presenza è esigente perché un falso arriva subito, la caduta
            # può permettersi di meno perché deve superare altre due porte.
            riconosciute = [
                d for d in pacchetto.detections
                if etichette[d.label] == CLASSE_PERSONA
            ]
            persone = [d for d in riconosciute if d.confidence >= CONFIDENZA_MINIMA]
            forse_persone = [
                d for d in riconosciute if d.confidence >= CONFIDENZA_MINIMA_CADUTA
            ]
            adesso = time.monotonic()

            if persone:
                conferme += 1
                ultima_presenza = adesso
                if not presente and conferme >= CONFERME_PER_PRESENZA:
                    presente = True
                    da_quando = adesso
                    self.su_evento("person_detected", {
                        "persone": len(persone),
                        "confidenza": round(max(d.confidence for d in persone), 2),
                    })
            else:
                conferme = 0
                if presente and adesso - ultima_presenza >= SILENZIO_PER_ASSENZA_S:
                    presente = False
                    self.su_evento("person_lost", {
                        "durata_s": round(ultima_presenza - da_quando, 1),
                    })

            # ── la persona a terra ───────────────────────────────────────
            #
            # Sta **dopo** la presenza e non dentro: sono due domande diverse
            # sullo stesso fotogramma, e mescolarle vorrebbe dire che un
            # cambiamento all'una può rompere l'altra. La presenza è rimasta
            # esattamente com'era.
            #
            # Quando la caduta non si cerca si esce **qui**, in un punto solo,
            # e non con una condizione in più dentro ognuno dei rami che
            # seguono. Non è pulizia: sotto non c'è un solo `if` da indebolire
            # ma una finestra scorrevole con quattro variabili di stato, e
            # ognuna di quelle condizioni sarebbe un posto in cui, fra un anno,
            # qualcuno può dimenticarsene una. Per di più la rete semplice non
            # produce `spatialCoordinates`: quello che c'è sotto non
            # funzionerebbe comunque, e deve essere evidente, non sottile.
            if not self.a_terra_attivo:
                continue

            if self.taratura_in_corso is not None:
                # La taratura misura una persona **in piedi**, e lì la
                # confidenza è alta: si usa la lista esigente, così un
                # riconoscimento incerto non storce la retta.
                self._campiona_taratura(persone, adesso)

            sotto = [d for d in forse_persone if self.sotto_il_piano(d)]
            if forse_persone:
                finestra.append((
                    adesso,
                    bool(sotto),
                    max((d.confidence for d in sotto), default=0.0),
                ))
            if sotto:
                ultimo_sotto = adesso
            while finestra and adesso - finestra[0][0] > DURATA_PER_CADUTA_S:
                finestra.popleft()

            # La finestra deve essere **piena** di tempo, non solo di campioni:
            # senza questo controllo il primo fotogramma utile dopo l'accensione
            # basterebbe a far scattare l'allarme.
            piena = finestra and adesso - finestra[0][0] >= DURATA_PER_CADUTA_S * 0.9
            giu = sum(1 for _, sotto_il_piano, _ in finestra if sotto_il_piano)
            quota = giu / len(finestra) if finestra else 0.0

            # **Dieci secondi di finestra non sono dieci secondi di prove.**
            #
            # Nella finestra entrano solo i fotogrammi in cui qualcuno è stato
            # visto, e la scadenza li toglie per età: se la telecamera vede
            # pochissimo, restano tre osservazioni sparse su dieci secondi e la
            # quota sale a 1,0 su tre campioni. È successo il 26 agosto: il
            # collegamento USB è caduto in mezzo a una prova
            # (`X_LINK_ERROR`, riconnesso dopo cinque secondi), e all'allarme
            # che ne è seguito nel frattempo non c'era più nessuno davanti.
            #
            # «Non ho visto abbastanza» non è «ho visto una caduta». Se manca
            # la sostanza si tace, e lo si scrive: un allarme mancato per
            # mezzo minuto di cecità va saputo, perché la cecità è il guasto
            # vero e sta altrove — nel cavo.
            if piena and quota >= QUOTA_PER_CADUTA and len(finestra) < CAMPIONI_MINIMI_CADUTA:
                if adesso - ultimo_lamento >= RIPETI_CADUTA_S:
                    ultimo_lamento = adesso
                    log.warning(
                        "Condizione di caduta con troppo poche osservazioni: "
                        "%d in %.0f s (ne servono %d). La telecamera sta "
                        "vedendo a singhiozzo — controlla il collegamento.",
                        len(finestra), adesso - finestra[0][0],
                        CAMPIONI_MINIMI_CADUTA,
                    )
                    self.su_evento("rilevamento_incerto", {
                        "campioni": len(finestra),
                        "richiesti": CAMPIONI_MINIMI_CADUTA,
                        "su_secondi": round(adesso - finestra[0][0]),
                    })

            if piena and quota >= QUOTA_PER_CADUTA and len(finestra) >= CAMPIONI_MINIMI_CADUTA:
                if not a_terra or adesso - ultimo_allarme >= RIPETI_CADUTA_S:
                    a_terra = True
                    ultimo_allarme = adesso
                    self.su_evento("person_on_floor", {
                        # **Il conteggio serve alla regola, non alla
                        # telecamera.** Se in stanza c'è anche qualcun altro in
                        # piedi, con ogni probabilità sta già soccorrendo, e
                        # chi decide se allertare lo stesso è la piattaforma.
                        "persone": len(forse_persone),
                        # ⚠️ Questi numeri descrivono **la finestra**, non
                        # l'istante. Prima erano quelli del fotogramma in cui
                        # l'allarme scattava, e il 26 agosto ne è uscito un
                        # `person_on_floor` con «persone: 0, a_terra: 0,
                        # confidenza: 0» — vero riguardo a quel millesimo di
                        # secondo e inutile per capire su cosa si fondasse
                        # l'allarme. Un evento deve raccontare la prova che lo
                        # ha prodotto.
                        "a_terra": giu,
                        "campioni": len(finestra),
                        "quota": round(quota, 2),
                        "da_secondi": round(adesso - finestra[0][0]),
                        "confidenza": round(
                            max((c for _, sotto_il_piano, c in finestra if sotto_il_piano),
                                default=0.0), 2,
                        ),
                        # Perché chi legge il registro possa rifare il conto,
                        # invece di fidarsi di un booleano.
                        "pendenza": self.pendenza,
                    })
            elif a_terra and adesso - ultimo_sotto >= SILENZIO_PER_RIPRESA_S:
                a_terra = False
                finestra.clear()
                self.su_evento("person_recovered", {})

    def scatta(self) -> tuple[bytes, int, int]:
        """
        Una foto, che il rilevamento sia acceso o spento.

        Con il rilevamento acceso si prende l'ultimo fotogramma che sta già
        passando: costa zero e non disturba niente. Con il rilevamento spento la
        pipeline non esiste, e se ne apre una per il tempo di uno scatto —
        perché **la telecamera non si può tenere aperta due volte**, e tenerla
        aperta sempre per il caso raro sarebbe tenerla accesa senza motivo.
        """
        with self._blocco:
            jpeg = self._ultimo_jpeg
        if jpeg is None:
            jpeg = self._scatto_isolato()
        larghezza, altezza = misura(jpeg)
        return jpeg, larghezza, altezza

    def _scatto_isolato(self) -> bytes:
        import depthai as dai

        with dai.Pipeline() as pipeline:
            camera = pipeline.create(dai.node.Camera).build()
            codificatore = pipeline.create(dai.node.VideoEncoder)
            codificatore.setProfile(dai.VideoEncoderProperties.Profile.MJPEG)
            camera.requestOutput(DIMENSIONE, type=dai.ImgFrame.Type.NV12).link(
                codificatore.input
            )
            coda = codificatore.bitstream.createOutputQueue()
            pipeline.start()
            # I primi fotogrammi escono mentre l'esposizione si sta ancora
            # assestando: vengono scuri o slavati. Se ne butta via qualcuno.
            for _ in range(FOTOGRAMMI_DA_SCARTARE):
                pacchetto = coda.get()
        return bytes(pacchetto.getData())


def misura(jpeg: bytes) -> tuple[int, int]:
    """
    Le dimensioni lette dall'intestazione del JPEG.

    `getWidth()` sul pacchetto **non** va usato: su un flusso già codificato
    restituisce numeri senza senso — misurato, 111618×111632 per un fotogramma
    che era 1920×1080. Meglio leggerle dal file vero che fidarsi di un campo che
    in questo contesto non significa niente: quei due numeri finiscono sotto la
    miniatura in amministrazione, e una didascalia falsa è peggio di nessuna
    didascalia.
    """
    posizione = 2
    while posizione < len(jpeg) - 9:
        if jpeg[posizione] != 0xFF:
            posizione += 1
            continue
        marcatore = jpeg[posizione + 1]
        # I marcatori SOF portano le dimensioni; C4, C8 e CC sono altra roba.
        if 0xC0 <= marcatore <= 0xCF and marcatore not in (0xC4, 0xC8, 0xCC):
            altezza, larghezza = struct.unpack(">HH", jpeg[posizione + 5:posizione + 9])
            return larghezza, altezza
        posizione += 2 + struct.unpack(">H", jpeg[posizione + 2:posizione + 4])[0]
    raise ValueError("intestazione JPEG illeggibile")


def invia_immagine(
    configurazione: dict[str, Any],
    jpeg: bytes,
    larghezza: int,
    altezza: int,
    azione_id: str,
) -> int:
    """Stesso endpoint del robot, stesse intestazioni: nessuna eccezione per noi."""
    richiesta = urllib.request.Request(
        f"{configurazione['endpoint'].rstrip('/')}"
        f"/api/v1/devices/{configurazione['device_id']}/immagini",
        data=jpeg,
        headers={
            "Content-Type": "image/jpeg",
            "Authorization": f"Bearer {configurazione['api_key']}",
            "X-Larghezza": str(larghezza),
            "X-Altezza": str(altezza),
            "X-Azione": azione_id,
        },
    )
    with urllib.request.urlopen(richiesta, timeout=TIMEOUT_INVIO_S) as risposta:
        return json.loads(risposta.read()).get("id")


def esegui(
    configurazione: dict[str, Any],
    telecamera: Telecamera,
    azione: dict[str, Any],
) -> tuple[str, str]:
    """
    Cosa fare quando la piattaforma ordina qualcosa.

    Un ordine che non si sa eseguire va **rifiutato esplicitamente**, non
    ignorato: un dispositivo che tace lascia il piano appeso fino alla scadenza
    del riarmo, uno che dice «non so farlo» lo fa fallire subito e nel registro
    si legge perché.
    """
    nome = azione.get("name")

    if nome == "start_detection":
        telecamera.accendi()
        return "success", "rilevamento acceso"

    if nome == "stop_detection":
        telecamera.spegni()
        return "success", "rilevamento spento"

    if nome == "tara_pavimento":
        # Non è più nel manifest quando la caduta non si cerca, ma l'ordine può
        # arrivare lo stesso: da un piano scritto prima, o da una pagina rimasta
        # aperta in un'altra scheda. Si risponde **perché** no, non «azione non
        # implementata», che manderebbe a cercare un guasto dove non c'è.
        if not telecamera.a_terra_attivo:
            return "failed", (
                "questa telecamera cerca solo la presenza, non le persone a "
                "terra: non c'è nessun pavimento da tarare "
                "(rileva_persone_a_terra è spento nella sua configurazione)"
            )

        # Serve la pipeline accesa: la taratura misura le stesse rilevazioni
        # del rilevamento. Accenderla di nascosto sarebbe sbagliato — una
        # telecamera si accende perché qualcuno l'ha deciso — quindi si dice
        # che manca, invece di farlo.
        if not telecamera.attiva:
            return "failed", (
                "il rilevamento è spento: accendilo (start_detection) e ripeti "
                "la taratura"
            )
        telecamera.avvia_taratura()
        return "success", (
            f"taratura avviata: una persona deve camminare IN PIEDI nel campo "
            f"visivo per {DURATA_TARATURA_S:.0f} secondi"
        )

    if nome != "capture_image":
        log.warning("Ordine non implementato: %s", nome)
        return "failed", f"azione non implementata su questo dispositivo: {nome}"

    try:
        jpeg, larghezza, altezza = telecamera.scatta()
    except Exception as errore:
        # Il caso più probabile è la telecamera scollegata, che non è un guasto
        # del software: va detto per quello che è.
        log.error("Scatto fallito: %s", errore)
        return "failed", f"scatto fallito: {errore}"

    log.info("Scattata %d×%d, %d KB", larghezza, altezza, len(jpeg) // 1024)

    try:
        id_immagine = invia_immagine(
            configurazione, jpeg, larghezza, altezza, azione["action_id"]
        )
    except Exception as errore:
        log.error("Invio fallito: %s", errore)
        return "failed", f"invio fallito: {errore}"

    log.info("Inviata: immagine #%s", id_immagine)
    return "success", f"immagine {id_immagine} inviata"


def riferisci(
    configurazione: dict[str, Any],
    azione_id: str,
    stato: str,
    dettaglio: str,
) -> dict[str, Any]:
    return chiama(
        configurazione["endpoint"],
        "/api/v1/continue",
        {
            "device_id": configurazione["device_id"],
            "session_id": None,
            "action_id": azione_id,
            "status": stato,
            "detail": dettaglio,
        },
        configurazione["api_key"],
    )


def segnala(configurazione: dict[str, Any], tipo: str, dati: dict[str, Any]) -> None:
    """
    Manda un evento alla piattaforma, e se non ci riesce **lo lascia perdere**.

    Un evento è una notizia che vale adesso: «c'è una persona» ritrasmesso fra
    dieci minuti non è più vero, e una coda di eventi vecchi da smaltire
    racconterebbe alla piattaforma una casa che non esiste. Meglio perderne uno
    che inventarne uno.
    """
    try:
        chiama(
            configurazione["endpoint"],
            f"/api/v1/devices/{configurazione['device_id']}/eventi",
            {"device_id": configurazione["device_id"], "type": tipo, "data": dati},
            configurazione["api_key"],
        )
        log.info("Evento: %s %s", tipo, dati)
    except Exception as errore:
        log.warning("Evento %s non riferito: %s", tipo, errore)


# ── ciclo ──────────────────────────────────────────────────────────────────

def ciclo(configurazione: dict[str, Any], telecamera: Telecamera) -> None:
    manifest_inviato = False
    raggiungibile: bool | None = None
    eseguito = False

    while True:
        eseguito = False
        try:
            if not manifest_inviato:
                invia_manifest(configurazione)
                manifest_inviato = True

            risposta = battito(
                configurazione,
                occupato=False,
                # Che la telecamera stia guardando o no non è un dettaglio
                # tecnico: è la cosa che chi vive in quella casa ha diritto
                # di poter verificare in qualunque momento.
                stato={
                    "detection_active": telecamera.attiva,
                    # Solo se c'è un pavimento da tarare: uno stato che il
                    # manifest non dichiara è uno stato che nessuna pagina sa
                    # come chiamare, e che resterebbe lì a dire «falso» per
                    # una cosa che non si sta facendo.
                    **({"pavimento_tarato": telecamera.tarata}
                       if telecamera.a_terra_attivo else {}),
                    "fotogrammi": telecamera.analizzati,
                    "flusso_fermo_da_s": telecamera.flusso_fermo_da_s,
                },
            )

            if raggiungibile is not True:
                log.info("Piattaforma raggiungibile")
                raggiungibile = True

            azione = risposta.get("action")
            while azione:
                eseguito = True
                stato, dettaglio = esegui(configurazione, telecamera, azione)
                seguito = riferisci(
                    configurazione, azione["action_id"], stato, dettaglio
                )
                azione = seguito.get("action")

        except urllib.error.HTTPError as errore:
            log.error("La piattaforma ha rifiutato: HTTP %s %s",
                      errore.code, errore.read().decode(errors="replace")[:200])
            # Una chiave revocata o un manifest rifiutato non si risolvono
            # riprovando in fretta: si aspetta il battito successivo come per
            # qualunque altro guasto, senza affollare il log.
            manifest_inviato = False
        except Exception as errore:
            if raggiungibile is not False:
                log.warning("Piattaforma non raggiungibile: %s", errore)
                raggiungibile = False
            # Se la piattaforma è ripartita da zero, il manifest se n'è andato
            # con lei: al primo battito riuscito va rimandato.
            manifest_inviato = False

        # **Dopo un'azione si batte subito.**
        #
        # Un'azione cambia lo stato del dispositivo — il rilevamento si accende,
        # la taratura comincia — e aspettare il battito successivo significa
        # che per venti secondi la pagina racconta il contrario di quello che è
        # appena stato ordinato. È successo: rilevamento acceso alle 18:54:39,
        # con la persona già riconosciuta, e la scheda che continuava a dire
        # «spento». Chi guarda conclude che non funziona, e ha ragione a
        # concluderlo — l'unica cosa che poteva vedere diceva così.
        #
        # Il rimedio non è far dedurre alla piattaforma che il rilevamento è
        # acceso perché l'ordine è riuscito: sarebbe la piattaforma a indovinare
        # lo stato di un dispositivo, e prima o poi indovinerebbe male. Resta il
        # dispositivo a riferire — solo, lo fa quando è successo qualcosa invece
        # che a orologio.
        if eseguito:
            continue

        time.sleep(INTERVALLO_BATTITO_S)


def elenca() -> None:
    """
    Chi c'è collegato, e a quale configurazione appartiene.

    Serve perché due OAK-D identiche non si distinguono guardandole, e
    l'associazione fra il seriale e il file è l'unica cosa che le tiene
    separate. Senza questo comando la si legge aprendo dei JSON, che è come
    dire che non si può leggere.
    """
    import depthai as dai

    cartella = Path(__file__).resolve().parent
    configurazioni = {}
    for percorso in sorted(cartella.glob("configurazione*.json")):
        try:
            configurazioni[percorso] = json.loads(percorso.read_text())
        except json.JSONDecodeError as errore:
            print(f"  ⚠️  {percorso.name} illeggibile: {errore}")

    presenti = {d.getDeviceId(): d for d in dai.Device.getAllAvailableDevices()}
    rivendicati = {
        c["mx_id"]: (p, c) for p, c in configurazioni.items() if c.get("mx_id")
    }

    print("\nCollegate al Mac:")
    if not presenti:
        print("  nessuna")
    for seriale, info in sorted(presenti.items()):
        percorso, configurazione = rivendicati.get(seriale, (None, {}))
        if percorso is None:
            chi = "— nessuna configurazione la rivendica"
        else:
            chi = (f"{configurazione.get('nome') or configurazione.get('device_id')}"
                   f"   ({percorso.name}"
                   + (f", {configurazione['luogo']}" if configurazione.get("luogo") else "")
                   + ")")
        print(f"  {seriale}  porta {info.name:6}  →  {chi}")

    orfane = [(p, c) for p, c in configurazioni.items()
              if c.get("mx_id") and c["mx_id"] not in presenti]
    if orfane:
        print("\nConfigurate ma NON collegate:")
        for percorso, c in orfane:
            print(f"  {c['mx_id']}  {c.get('nome') or c.get('device_id')}  ({percorso.name})")

    senza = [(p, c) for p, c in configurazioni.items() if not c.get("mx_id")]
    if senza:
        print("\nSenza seriale — prenderanno la prima libera che trovano:")
        for percorso, c in senza:
            print(f"  {c.get('nome') or c.get('device_id') or '?'}  ({percorso.name})")

    print("\nPer legare una telecamera a una configurazione:")
    print("  python3 oakd/agente.py --configurazione oakd/<file>.json "
          "--associa <seriale>")
    print("Per dire in che stanza sta:")
    print("  python3 oakd/agente.py --configurazione oakd/<file>.json "
          "--luogo cameretta")
    print("\nPer capire **quale sia fisicamente**: falle scattare una foto "
          "dalla piattaforma\ne guarda cosa inquadrano — è l'unico modo, "
          "sono identiche.\n")


def main() -> int:
    argomenti = argparse.ArgumentParser(description="Agente OAK-D per DomusMind")
    argomenti.add_argument("--endpoint", help="Indirizzo della piattaforma")
    argomenti.add_argument(
        "--configurazione", type=Path, default=CONFIGURAZIONE,
        help="Il file di questa telecamera: uno per ciascuna, se ce n'è più di una",
    )
    argomenti.add_argument("--codice", help="Codice di accoppiamento, solo la prima volta")
    argomenti.add_argument("--elenca", action="store_true",
                           help="Chi è collegato e a quale configurazione appartiene")
    argomenti.add_argument("--associa", metavar="SERIALE",
                           help="Lega questa configurazione a una telecamera precisa")
    argomenti.add_argument("--luogo", help="In che stanza sta questa telecamera")
    argomenti.add_argument("--nome", help="Come si chiama nell'amministrazione")
    argomenti.add_argument(
        "--rileva", action="store_true",
        help="Accende subito il rilevamento invece di aspettare un ordine",
    )
    scelte = argomenti.parse_args()

    if scelte.elenca:
        elenca()
        return 0

    configurazione = carica(scelte.configurazione)

    # Le modifiche alla configurazione si applicano e basta: sono comandi di
    # manutenzione, non un avvio.
    modificata = False
    for campo, valore in (("mx_id", scelte.associa), ("luogo", scelte.luogo),
                          ("nome", scelte.nome)):
        if valore:
            configurazione[campo] = valore
            modificata = True
            print(f"{scelte.configurazione.name}: {campo} = {valore}")
    if modificata:
        salva(configurazione, scelte.configurazione)
        print("Salvato. Riavvia l'agente perché abbia effetto:  "
              "./domusmind.sh riavvia oakd")
        return 0
    if scelte.endpoint:
        configurazione["endpoint"] = scelte.endpoint
    if "endpoint" not in configurazione:
        log.error("Manca l'indirizzo della piattaforma: usa --endpoint")
        return 2

    identificativo(configurazione, scelte.configurazione)
    salva(configurazione, scelte.configurazione)

    if scelte.codice:
        accoppia(configurazione, scelte.codice)
        salva(configurazione, scelte.configurazione)
    if "api_key" not in configurazione:
        log.error("Non accoppiato: serve --codice con un codice preso dall'amministrazione")
        return 2

    log.info("Agente OAK-D %s → %s", configurazione["device_id"], configurazione["endpoint"])
    telecamera = Telecamera(
        su_evento=lambda tipo, dati: segnala(configurazione, tipo, dati),
        configurazione=configurazione,
        percorso=scelte.configurazione,
    )
    if scelte.rileva:
        telecamera.accendi()

    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    ciclo(configurazione, telecamera)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
