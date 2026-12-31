#!/usr/bin/env python3
"""
L'agente delle telecamere EZVIZ del giardino.

Il terzo tipo di dispositivo, e il primo in cui **l'intelligenza sta sul
computer di casa e non a bordo**. La OAK-D esegue il proprio modello sul
processore della telecamera e non fa uscire un fotogramma; queste no — sono
telecamere normali che trasmettono video, e il riconoscimento lo facciamo noi.
I fotogrammi restano dentro casa, ma attraversano la rete: è meno di quanto
offre la OAK-D, e va detto invece che lasciato intendere.

**Tutto in locale.** Lo stream è RTSP sulla LAN, il modello gira qui, e l'unica
cosa che serve è il codice di verifica stampato sull'etichetta di ciascuna
telecamera. Nessun account, nessun cloud, nessuna dipendenza da internet: il
percorso cloud era necessario finché RTSP era spento, e adesso non serve più.

Un processo, **due identità**: le telecamere si accoppiano separatamente e
dichiarano ciascuna il proprio manifest, ma condividono un solo modello
caricato in memoria. Duplicare il runtime di inferenza per due flussi che
insieme costano il quattro per cento di un core sarebbe uno spreco senza
ragione.

**Due modi di guardare, scelti per telecamera.** Senza `campionamento_s` nella
configurazione si tiene il flusso aperto e si analizza un fotogramma al
secondo: si vede tutto, e si paga la decodifica continua — 141% di un core su
quattro per due telecamere, misurato sul NUC. Con `campionamento_s: 30` si
apre il flusso, si guarda, si chiude, e si ripete ogni trenta secondi: costa
quasi niente e si è ciechi fra un campione e l'altro. Il giardino, dove chi
entra ci resta, è il caso in cui conviene.

Avvio la prima volta, un codice per ciascuna telecamera:

    python3 ezviz/agente.py --endpoint http://192.168.1.33:8000 \\
        --codice-accoppiamento 123456

Poi basta:

    python3 ezviz/agente.py
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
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
log = logging.getLogger("ezviz")

CONFIGURAZIONE = Path(__file__).resolve().parent / "configurazione.json"
RADICE = Path(__file__).resolve().parent.parent

# Lo stesso intervallo del robot e della OAK-D. Non è eleganza: è il tempo
# massimo entro cui un compito programmato parte, e dispositivi con ritardi
# diversi renderebbero difficile spiegare perché uno risponde prima dell'altro.
INTERVALLO_BATTITO_S = 20.0
TIMEOUT_S = 5.0
TIMEOUT_INVIO_S = 20.0


# ── configurazione ─────────────────────────────────────────────────────────

def carica() -> dict[str, Any]:
    if CONFIGURAZIONE.exists():
        return json.loads(CONFIGURAZIONE.read_text())
    return {}


def salva(configurazione: dict[str, Any]) -> None:
    CONFIGURAZIONE.write_text(json.dumps(configurazione, indent=2) + "\n")


def codice_di(seriale: str) -> str:
    """
    Il codice di verifica di **quella** telecamera, dal `.env` del progetto.

    Sta lì e non in `configurazione.json` per la stessa ragione delle
    credenziali della posta: è un segreto, e i segreti stanno in un file solo,
    che non finisce in nessun repository.
    """
    percorso = RADICE / ".env"
    if percorso.exists():
        for riga in percorso.read_text().splitlines():
            riga = riga.strip()
            if riga.startswith(f"EZVIZ_CODICE_{seriale}="):
                return riga.partition("=")[2].strip().strip("'\"")
    return os.environ.get(f"EZVIZ_CODICE_{seriale}", "")


# ── manifest ───────────────────────────────────────────────────────────────

def manifest(nome: str) -> dict[str, Any]:
    """
    Cosa questa telecamera dichiara di saper fare.

    **La sirena non c'è**, benché l'hardware ce l'abbia e il cloud offra un
    comando per attivarla. Provata: `sound_alarm` risponde `True` e la
    telecamera resta muta, e il comando per spegnerla dà errore. Un attuatore
    si dichiara quando è stato visto funzionare — e in un attuatore che fa
    rumore fuori casa, «fermalo» deve essere affidabile almeno quanto
    «avvialo».
    """
    return {
        "capabilities": [
            {
                "name": "start_detection",
                "description": "Accende il riconoscimento di presenza: da quel momento "
                               "la telecamera segnala quando qualcuno entra o esce dal "
                               "campo visivo. Resta acceso finché non lo si ferma.",
                "category": "sensing",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                "name": "stop_detection",
                "description": "Spegne il riconoscimento di presenza.",
                "category": "sensing",
                "parameters": {"type": "object", "properties": {}},
            },
            {
                # **Stesso nome del robot e della OAK-D**, di proposito: un
                # piano scritto una volta si programma su qualunque dispositivo
                # senza riscriverlo. È il primo posto in cui si vede che sono
                # davvero intercambiabili.
                "name": "capture_image",
                "description": "Scatta una fotografia di quello che la telecamera "
                               "inquadra e la invia alla piattaforma.",
                "category": "media",
                "parameters": {"type": "object", "properties": {}},
            },
        ],
        "context": {"locations": [nome], "aliases": {}, "media": [], "apps": []},
        "state": [
            {
                "name": "detection_active",
                "description": "Se il riconoscimento di presenza è acceso in questo momento.",
            },
        ],
        "events": [
            {
                "name": "person_detected",
                "description": "Una persona è entrata nel campo visivo della telecamera. "
                               "**Stesso nome della OAK-D e del robot**: una regola "
                               "scritta per l'una vale per l'altra.",
            },
            {
                "name": "person_lost",
                "description": "La persona non è più nel campo visivo.",
            },
        ],
    }


# ── protocollo ─────────────────────────────────────────────────────────────

def chiama(endpoint: str, percorso: str, corpo: dict[str, Any],
           chiave: str | None = None) -> dict[str, Any]:
    richiesta = urllib.request.Request(
        f"{endpoint.rstrip('/')}{percorso}",
        data=json.dumps(corpo).encode(),
        headers={"Content-Type": "application/json"},
    )
    if chiave:
        richiesta.add_header("Authorization", f"Bearer {chiave}")
    with urllib.request.urlopen(richiesta, timeout=TIMEOUT_S) as risposta:
        return json.loads(risposta.read())


def accoppia(endpoint: str, device_id: str, nome: str, codice: str) -> str:
    risposta = chiama(endpoint, "/api/v1/devices/pair", {
        "device_id": device_id,
        "kind": "camera.ezviz",
        "name": nome,
        "pairing_code": codice,
    })
    log.info("%s accoppiata", nome)
    return risposta["api_key"]


# ── la telecamera ──────────────────────────────────────────────────────────

#: Un fotogramma al secondo. Misurato su M4 Pro: un giro su **due** telecamere
#: costa 42 ms, cioè il quattro per cento di un core. C'è margine per alzarlo,
#: e servirà per distinguere chi passa da chi si ferma — ma si comincia dal
#: minimo che risponde alla domanda, non dal massimo che la macchina regge.
#:
#: ⚠️ Quei 42 ms sono **del Mac con la GPU Apple**, e non si trasferiscono al
#: NUC, dove torch è solo-CPU. E non sono nemmeno il costo vero: il ciclo
#: decodifica il flusso intero a 25 fps — deve, se no la sessione RTSP muore —
#: e quella è la parte che si sente sul processore, non l'inferenza al secondo.
#: Prima di dire quanto costa a casa, va rimisurato a casa.
INTERVALLO_ANALISI_S = 1.0

#: Sotto questa confidenza non è una persona. Più alta di quella della OAK-D
#: per le cadute (0,5) perché qui il caso è diverso: una persona in piedi in
#: giardino, che YOLO riconosce bene.
CONFIDENZA_MINIMA = 0.45

#: Dove gira il modello: lo sceglie la macchina, non il codice.
#:
#: Qui c'era scritto `mps` — la GPU Apple — perché l'agente è nato e si è
#: misurato sul Mac. Sul NUC di casa, dove gira davvero, quella riga è falsa:
#: torch è la ruota solo-CPU e `mps` non esiste.
#:
#: **Il difetto non si vedeva, ed è la parte che vale la pena ricordare.**
#: L'agente parte, si accoppia, manda il manifest e batte regolarmente — cioè
#: tutto quello che si guarda per dire «funziona». `mps` compare in un punto
#: solo, dentro il ciclo di riconoscimento, e quel ciclo parte unicamente
#: quando qualcuno accende il rilevamento, che di proposito non si accende da
#: sé. Un guasto che aspetta il primo uso vero è peggio di uno che impedisce
#: l'avvio: il secondo lo trova chi installa, il primo chi si fida.
#:
#: Resta `None` finché il modello non è caricato, e `None` significa «scegli
#: tu» per ultralytics: è la risposta giusta anche come ripiego.
DISPOSITIVO: str | None = None


def _scegli_dispositivo() -> str:
    """
    La scheda se c'è, altrimenti il processore.

    Si chiama **una volta**, dopo che il modello è stato caricato e torch è già
    in memoria: importarlo apposta per rispondere a questa domanda costerebbe
    più della risposta. E si sceglie una volta sola e non a ogni fotogramma,
    perché è una proprietà della macchina, non del fotogramma.
    """
    import torch

    if torch.cuda.is_available():
        return "cuda"
    mps = getattr(torch.backends, "mps", None)
    if mps is not None and mps.is_available():
        return "mps"
    return "cpu"

#: Quante conferme per dire «c'è» e quanti secondi di vuoto per dire «non c'è
#: più». Con un'analisi al secondo, tre conferme sono tre secondi: abbastanza
#: da escludere un riflesso, poco da non perdere chi attraversa.
#:
#: L'assenza è più lenta di proposito, come sulla OAK-D: chi è in giardino si
#: gira, si china, passa dietro un albero — e dichiararlo troppo presto
#: produrrebbe una raffica di «entrato/uscito» per qualcuno che non se n'è mai
#: andato.
CONFERME_PER_PRESENZA = 3
SILENZIO_PER_ASSENZA_S = 10.0

#: Nel campionamento rado le conferme sono **una sola**, e l'assenza vuole due
#: campioni vuoti di fila.
#:
#: Tre conferme a un campione ogni trenta secondi vorrebbero dire un minuto e
#: mezzo per accorgersi di qualcuno in giardino, cioè il tempo che ci mette ad
#: andarsene. Le tre conferme servivano a escludere un riflesso in un flusso a
#: un fotogramma al secondo; qui la difesa dai falsi non può essere la
#: ripetizione, e resta la confidenza del modello.
#:
#: L'assenza invece non può essere immediata, per la ragione di sempre: chi si
#: china dietro una siepe per un campione non se n'è andato.
CONFERME_PER_PRESENZA_RADO = 1
CAMPIONI_VUOTI_PER_ASSENZA = 2

#: Quanti intervalli di silenzio prima di dire che il flusso è fermo, quando si
#: campiona rado. Il valore fisso di 45 secondi è tarato sul flusso continuo e
#: in questa modalità sarebbe un allarme permanente: con un campione al minuto,
#: cinquantanove secondi di nulla sono il funzionamento normale.
INTERVALLI_PER_FLUSSO_FERMO = 3

#: **TCP e non UDP**, impostato una volta sola per tutto il processo.
#:
#: Su una rete di casa con il wifi in mezzo UDP perde pacchetti e i fotogrammi
#: arrivano a pezzi; un'analisi al secondo non ha bisogno della bassa latenza
#: che UDP comprerebbe.
#:
#: Stava dentro il ciclo di ogni telecamera, e con due thread che la scrivevano
#: mentre l'altro apriva il flusso il risultato era **nessun fotogramma
#: leggibile su nessuna delle due** — mentre la stessa lettura, da sola nel
#: thread principale, funzionava sei volte su sei. Una variabile globale
#: scritta da più thread: il difetto non somigliava per niente alla sua causa.
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp"

#: L'apertura di un flusso si serializza: FFmpeg non gradisce due
#: inizializzazioni in parallelo, e costa un paio di secondi una volta sola.
_APERTURA = threading.Lock()

#: Il flusso principale. Quello secondario (`sub`) esiste ed è più leggero:
#: si passerà a quello se un giorno le telecamere saranno molte.
PERCORSO_RTSP = "/h264/ch1/main/av_stream"

#: Quanti fotogrammi leggere per arrivare a quello attuale. Con un secondo di
#: pausa e 15-25 fps il buffer ne accumula parecchi; questi bastano a stare
#: vicini al presente senza decodificarli tutti.
SCARTI_PER_ALLINEARSI = 6

#: Quanti fotogrammi perduti di fila prima di riaprire il flusso. Una rete di
#: casa perde qualche pacchetto; una connessione morta li perde tutti.
FOTOGRAMMI_PERDUTI_PER_RIAPRIRE = 50

#: Dopo quanti secondi senza un fotogramma il flusso si dichiara fermo.
#:
#: Serve un orologio e non un contatore di fallimenti, perché il guasto
#: peggiore **non fallisce**: `read()` resta dentro e non torna. Riprodotto con
#: un inoltro TCP che smette di inoltrare senza chiudere — cento fotogrammi, poi
#: quarantacinque secondi di attesa senza un errore. Le opzioni `timeout`,
#: `stimeout` e `rw_timeout` di FFmpeg vengono accettate e **non scattano**:
#: provate tutte e tre sullo stesso guasto finto.
#:
#: Più lungo del battito, se no un giro un po' lento verrebbe scambiato per un
#: guasto.
SILENZIO_PER_FLUSSO_FERMO_S = 45.0


class Telecamera:
    """
    Una telecamera: il suo flusso, il suo stato, la sua identità.

    Il modello **non sta qui**: è uno solo per tutte, passato da fuori. Caricare
    una rete neurale per telecamera sarebbe sprecare centinaia di megabyte per
    ripetere lo stesso calcolo.
    """

    def __init__(self, seriale: str, ip: str, nome: str, su_evento,
                 campionamento_s: float = 0.0) -> None:
        self.seriale = seriale
        self.ip = ip
        self.nome = nome
        self.su_evento = su_evento
        # **Zero vuol dire flusso continuo**, cioè il comportamento di sempre.
        # Si sceglie per telecamera e non per impianto perché le due modalità
        # non vedono la stessa cosa: il flusso continuo coglie chi attraversa
        # il campo in due secondi, il campionamento rado no. Per un giardino
        # dove chi entra ci resta va benissimo; per un corridoio no.
        self.campionamento_s = max(0.0, float(campionamento_s))
        self.attiva = False
        # Quanti fotogrammi ha guardato davvero, e quando ne è arrivato
        # l'ultimo. Non sono statistiche: sono la differenza fra «guardo e non
        # c'è nessuno» e «non sto guardando più», che senza di loro nel
        # registro **si scrivono nello stesso modo**, cioè non si scrivono.
        self.analizzati = 0
        self.ultimo_fotogramma = 0.0
        self._ultimo_jpeg: bytes | None = None
        self._blocco = threading.Lock()
        self._fermare = threading.Event()

    @property
    def url(self) -> str:
        codice = codice_di(self.seriale)
        return f"rtsp://admin:{codice}@{self.ip}:554{PERCORSO_RTSP}"

    @property
    def silenzio_massimo_s(self) -> float:
        """
        Dopo quanti secondi senza fotogrammi il flusso si dichiara fermo.

        **Dipende dalla modalità, e deve.** I 45 secondi fissi sono tarati sul
        flusso continuo, dove un secondo di silenzio è già un'anomalia. Con un
        campione al minuto sarebbero un allarme che suona sempre — e un allarme
        che suona sempre è un allarme spento.
        """
        if not self.campionamento_s:
            return SILENZIO_PER_FLUSSO_FERMO_S
        return max(SILENZIO_PER_FLUSSO_FERMO_S,
                   INTERVALLI_PER_FLUSSO_FERMO * self.campionamento_s)

    def accendi(self, modello) -> None:
        """
        **Non parte da sola all'avvio**, come la OAK-D e per la stessa ragione:
        una telecamera che comincia a guardare appena si accende il computer è
        una cosa che si decide, non che si trova già fatta.
        """
        if self.attiva:
            return
        self._fermare.clear()
        quale = self._ciclo_rado if self.campionamento_s else self._ciclo
        threading.Thread(target=quale, args=(modello,), daemon=True).start()

    def spegni(self) -> None:
        self._fermare.set()

    def _ciclo(self, modello) -> None:
        import cv2

        with _APERTURA:
            flusso = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
        if not flusso.isOpened():
            log.error("%s: flusso non apribile — controlla il codice di verifica "
                      "e che RTSP sia acceso", self.nome)
            return

        larghezza = int(flusso.get(cv2.CAP_PROP_FRAME_WIDTH))
        altezza = int(flusso.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.analizzati = 0
        self.ultimo_fotogramma = time.monotonic()
        self.attiva = True
        log.info("%s: riconoscimento acceso, %dx%d", self.nome, larghezza, altezza)

        presente = False
        conferme = 0
        ultima_presenza = 0.0
        da_quando = 0.0
        perduti = 0
        ultima_analisi = 0.0

        try:
            while not self._fermare.is_set():
                # **Si legge in continuo, si analizza una volta al secondo.**
                #
                # Non è un'ottimizzazione: è l'unico modo perché il flusso
                # sopravviva. Leggendone sei al secondo su venticinque, il
                # buffer si riempie e la sessione RTSP **muore dopo ventun
                # secondi** — misurato, con una sola telecamera, un solo
                # thread e nessuna inferenza. Tutti i collaudi precedenti
                # duravano meno di venti secondi, e per questo la vedevano
                # funzionare.
                #
                # Decodificare tutto costa qualche punto di processore e
                # tiene la connessione viva. Il modello invece gira una volta
                # al secondo: quello era e resta il vincolo che conta.
                ok, ultimo = flusso.read()
                if not ok:
                    perduti += 1
                    if perduti >= FOTOGRAMMI_PERDUTI_PER_RIAPRIRE:
                        log.warning("%s: flusso interrotto, riapro", self.nome)
                        flusso.release()
                        with _APERTURA:
                            flusso = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
                        perduti = 0
                    time.sleep(0.05)
                    continue
                perduti = 0
                fotogramma = ultimo
                self.ultimo_fotogramma = time.monotonic()

                if time.monotonic() - ultima_analisi < INTERVALLO_ANALISI_S:
                    continue
                ultima_analisi = time.monotonic()
                self.analizzati += 1

                with self._blocco:
                    riuscito, codificato = cv2.imencode(
                        ".jpg", fotogramma, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if riuscito:
                        self._ultimo_jpeg = codificato.tobytes()

                esito = modello.predict(
                    fotogramma, classes=[0], conf=CONFIDENZA_MINIMA,
                    verbose=False, device=DISPOSITIVO,
                )[0]
                persone = len(esito.boxes)
                adesso = time.monotonic()

                if persone:
                    conferme += 1
                    ultima_presenza = adesso
                    if not presente and conferme >= CONFERME_PER_PRESENZA:
                        presente = True
                        da_quando = adesso
                        self.su_evento(self, "person_detected", {
                            "persone": persone,
                            "confidenza": round(max(float(b.conf) for b in esito.boxes), 2),
                        })
                else:
                    conferme = 0
                    if presente and adesso - ultima_presenza >= SILENZIO_PER_ASSENZA_S:
                        presente = False
                        self.su_evento(self, "person_lost", {
                            "durata_s": round(ultima_presenza - da_quando, 1),
                        })

                # Nessuna pausa: la lettura continua è ciò che tiene vivo il
                # flusso, e `read()` si blocca da sé al ritmo della telecamera.
        finally:
            flusso.release()
            self.attiva = False
            with self._blocco:
                self._ultimo_jpeg = None
            log.info("%s: riconoscimento spento", self.nome)

    def _un_fotogramma(self):
        """
        Apre il flusso, prende un fotogramma buono, chiude. Un paio di secondi.

        È il gesto su cui si regge il campionamento rado, ed è lo stesso che
        `scatta()` faceva già da sé a riconoscimento spento: stava scritto due
        volte, e la seconda copia sarebbe invecchiata per conto suo.

        **Non si legge un fotogramma solo.** I primi di una connessione appena
        aperta arrivano spesso incompleti, e un fotogramma a metà dato in pasto
        al modello non è un errore che si vede: è una persona non riconosciuta.
        """
        import cv2

        with _APERTURA:
            flusso = cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
        try:
            if not flusso.isOpened():
                raise RuntimeError("flusso non apribile")
            fotogramma = None
            for _ in range(SCARTI_PER_ALLINEARSI):
                ok, ultimo = flusso.read()
                if ok:
                    fotogramma = ultimo
            if fotogramma is None:
                raise RuntimeError("nessun fotogramma")
            return fotogramma
        finally:
            flusso.release()

    def _ciclo_rado(self, modello) -> None:
        """
        Guarda ogni tanto, invece di guardare sempre.

        **Perché esiste.** Il ciclo continuo decodifica tutto il flusso — deve,
        o la sessione RTSP muore in ventun secondi — e quella decodifica è il
        costo vero. Misurato sul NUC di casa il 22 dicembre 2026, due
        telecamere accese insieme: **141% di un core su quattro**. La stessa
        cosa sul Mac con la GPU Apple costava il quattro per cento di un core,
        ed è il motivo per cui il problema non si era mai visto.

        Qui invece non c'è nessuna sessione da tenere viva: si apre, si guarda,
        si chiude. Si paga un paio di secondi per campione e non si paga niente
        fra un campione e l'altro.

        **Quello che si perde va detto, perché non è poco.** Fra un campione e
        il successivo la telecamera è cieca: chi attraversa il campo in dieci
        secondi, con un campione ogni trenta, non viene visto per niente — e
        nel registro non resta traccia del fatto che non è stato visto. Per un
        giardino, dove chi entra ci resta, è un affare; per un corridoio
        sarebbe una telecamera che mente.
        """
        import cv2

        log.info("%s: riconoscimento acceso, un campione ogni %g s",
                 self.nome, self.campionamento_s)
        self.analizzati = 0
        self.ultimo_fotogramma = time.monotonic()
        self.attiva = True

        presente = False
        conferme = 0
        vuoti = 0
        ultima_presenza = 0.0
        da_quando = 0.0

        try:
            while not self._fermare.is_set():
                inizio = time.monotonic()
                try:
                    fotogramma = self._un_fotogramma()
                except Exception as errore:                         # noqa: BLE001
                    # **Non si esce dal ciclo.** Un flusso che non si apre è
                    # quasi sempre temporaneo — la telecamera si riavvia, il
                    # wifi perde un colpo — e il ciclo continuo in quel caso
                    # riapre e va avanti. Uscire qui vorrebbe dire una
                    # telecamera che si spegne da sola e un `detection_active`
                    # che dice di no senza che nessuno l'abbia chiesto.
                    log.warning("%s: campione saltato: %s", self.nome, errore)
                    self._attendi_prossimo(inizio)
                    continue

                self.ultimo_fotogramma = time.monotonic()
                self.analizzati += 1

                with self._blocco:
                    riuscito, codificato = cv2.imencode(
                        ".jpg", fotogramma, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if riuscito:
                        self._ultimo_jpeg = codificato.tobytes()

                esito = modello.predict(
                    fotogramma, classes=[0], conf=CONFIDENZA_MINIMA,
                    verbose=False, device=DISPOSITIVO,
                )[0]
                persone = len(esito.boxes)
                adesso = time.monotonic()

                if persone:
                    vuoti = 0
                    conferme += 1
                    ultima_presenza = adesso
                    if not presente and conferme >= CONFERME_PER_PRESENZA_RADO:
                        presente = True
                        da_quando = adesso
                        self.su_evento(self, "person_detected", {
                            "persone": persone,
                            "confidenza": round(
                                max(float(b.conf) for b in esito.boxes), 2),
                        })
                else:
                    conferme = 0
                    vuoti += 1
                    if presente and vuoti >= CAMPIONI_VUOTI_PER_ASSENZA:
                        presente = False
                        self.su_evento(self, "person_lost", {
                            "durata_s": round(ultima_presenza - da_quando, 1),
                        })

                self._attendi_prossimo(inizio)
        finally:
            self.attiva = False
            with self._blocco:
                self._ultimo_jpeg = None
            log.info("%s: riconoscimento spento", self.nome)

    def _attendi_prossimo(self, inizio: float) -> None:
        """
        Aspetta fino al prossimo campione, **scontando il tempo già speso**.

        Con una pausa fissa l'intervallo vero sarebbe la pausa più i due
        secondi dell'apertura più l'inferenza: «ogni trenta secondi» diventerebbe
        ogni trentatré, e il numero scritto nella configurazione non sarebbe il
        numero che succede.

        Si aspetta su `_fermare` e non con `sleep`, così uno spegnimento
        chiesto a metà pausa non resta appeso mezzo minuto.
        """
        resto = self.campionamento_s - (time.monotonic() - inizio)
        if resto > 0:
            self._fermare.wait(resto)

    def scatta(self) -> bytes:
        """
        Una fotografia, che il riconoscimento sia acceso o spento.

        Acceso costa zero: si prende l'ultimo fotogramma che sta già passando.
        Spento si apre il flusso per il tempo di uno scatto — un paio di
        secondi, contro i ventisei che ci metteva la panoramica dal cloud.

        **Nel campionamento rado «l'ultimo» può avere mezzo minuto**, e per
        l'uso che se ne fa è giusto così: `capture_image` arriva subito dopo un
        `person_detected`, quindi quello che torna è esattamente il fotogramma
        in cui la persona è stata vista — meglio di uno nuovo scattato quando
        se n'è già andata.
        """
        with self._blocco:
            if self._ultimo_jpeg:
                return self._ultimo_jpeg

        import cv2

        fotogramma = self._un_fotogramma()
        riuscito, codificato = cv2.imencode(
            ".jpg", fotogramma, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if not riuscito:
            raise RuntimeError("codifica fallita")
        return codificato.tobytes()


# ── verso la piattaforma ───────────────────────────────────────────────────

def invia_immagine(endpoint: str, device_id: str, chiave: str,
                   jpeg: bytes, action_id: str | None) -> int:
    richiesta = urllib.request.Request(
        f"{endpoint.rstrip('/')}/api/v1/devices/{device_id}/immagini",
        data=jpeg,
        headers={"Content-Type": "image/jpeg", "Authorization": f"Bearer {chiave}"},
    )
    if action_id:
        richiesta.add_header("X-Azione", action_id)
    with urllib.request.urlopen(richiesta, timeout=TIMEOUT_INVIO_S) as risposta:
        return json.loads(risposta.read())["id"]


def esegui(stato: dict[str, Any], telecamera: Telecamera, modello,
           azione: dict[str, Any]) -> tuple[str, str]:
    """
    Un ordine che non si sa eseguire va **rifiutato esplicitamente**: un
    dispositivo che tace lascia il piano appeso fino alla scadenza, uno che
    dice «non so farlo» lo fa fallire subito e nel registro si legge perché.
    """
    nome = azione.get("name")

    if nome == "start_detection":
        telecamera.accendi(modello)
        return "success", "riconoscimento acceso"

    if nome == "stop_detection":
        telecamera.spegni()
        return "success", "riconoscimento spento"

    if nome != "capture_image":
        log.warning("Ordine non implementato: %s", nome)
        return "failed", f"azione non implementata su questo dispositivo: {nome}"

    try:
        jpeg = telecamera.scatta()
    except Exception as errore:                                     # noqa: BLE001
        log.error("%s: scatto fallito: %s", telecamera.nome, errore)
        return "failed", f"scatto fallito: {errore}"

    try:
        id_immagine = invia_immagine(
            stato["endpoint"], telecamera.seriale_dispositivo, stato["chiavi"][telecamera.seriale],
            jpeg, azione.get("action_id"),
        )
    except Exception as errore:                                     # noqa: BLE001
        log.error("%s: invio fallito: %s", telecamera.nome, errore)
        return "failed", f"invio fallito: {errore}"

    log.info("%s: immagine #%s inviata (%d KB)", telecamera.nome, id_immagine, len(jpeg) // 1024)
    return "success", f"immagine {id_immagine} inviata"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint")
    parser.add_argument("--codice-accoppiamento", dest="codice")
    parser.add_argument("--rileva", action="store_true",
                        help="accende subito il riconoscimento su tutte")
    scelte = parser.parse_args()

    configurazione = carica()
    if scelte.endpoint:
        configurazione["endpoint"] = scelte.endpoint
        salva(configurazione)
    if "endpoint" not in configurazione:
        log.error("Serve --endpoint la prima volta")
        return 2
    if not configurazione.get("telecamere"):
        log.error("Nessuna telecamera in %s. Trovale con "
                  "`python3 tools/prova_ezviz.py` e scrivile lì.", CONFIGURAZIONE.name)
        return 2

    endpoint = configurazione["endpoint"]
    chiavi = configurazione.setdefault("chiavi", {})

    for voce in configurazione["telecamere"]:
        seriale = voce["seriale"]
        if seriale in chiavi:
            continue
        if not scelte.codice:
            log.error("%s non è accoppiata: serve --codice-accoppiamento", seriale)
            return 2
        try:
            chiavi[seriale] = accoppia(
                endpoint, f"ezviz-{seriale.lower()}", voce["nome"], scelte.codice)
        except urllib.error.HTTPError as errore:
            # **Un codice, un dispositivo.** Si consuma al primo uso, quindi
            # con due telecamere servono due accoppiamenti separati. Senza
            # questo messaggio si legge solo «HTTP 403», che non dice cosa
            # fare — e la prima telecamera nel frattempo si è accoppiata,
            # quindi il rimedio è ripartire con un codice nuovo, non da capo.
            if errore.code == 403:
                log.error(
                    "%s: codice rifiutato. Un codice vale per un dispositivo solo "
                    "e si consuma: %s. Prendi un codice nuovo "
                    "dall'amministrazione e rilancia — le telecamere già "
                    "accoppiate non vengono ritoccate.",
                    seriale,
                    "le altre risultano già accoppiate" if chiavi else "questo era il primo",
                )
                return 2
            raise
        salva(configurazione)

    log.info("Carico il modello…")
    from ultralytics import YOLO
    modello = YOLO(str(Path(__file__).resolve().parent / "yolo11n.pt"))

    # **Si scrive nel registro quale si è scelto.** Il costo per fotogramma
    # cambia di un ordine di grandezza fra scheda e processore, e il primo
    # posto in cui lo si cerca quando la macchina arranca è questa riga.
    global DISPOSITIVO
    DISPOSITIVO = _scegli_dispositivo()
    log.info("Modello caricato, calcolo su %s", DISPOSITIVO)

    stato = {"endpoint": endpoint, "chiavi": chiavi}
    telecamere: dict[str, Telecamera] = {}

    def su_evento(telecamera: Telecamera, tipo: str, dati: dict[str, Any]) -> None:
        log.info("%s: %s %s", telecamera.nome, tipo, dati)
        try:
            # `device_id` va **anche nel corpo**, non solo nell'indirizzo: la
            # piattaforma li confronta, ed è quel confronto a impedire che una
            # chiave rubata a una telecamera racconti gli eventi di un'altra.
            # Senza, la richiesta non arriva nemmeno al controllo: la rifiuta
            # la validazione, con un 422 che parla di un campo mancante e non
            # dell'evento perso. Le prime presenze rilevate in giardino sono
            # finite così: riconosciute bene, e cadute qui.
            chiama(endpoint, f"/api/v1/devices/{telecamera.seriale_dispositivo}/eventi",
                   {"device_id": telecamera.seriale_dispositivo,
                    "type": tipo, "data": dati},
                   chiavi[telecamera.seriale])
        except Exception as errore:                                 # noqa: BLE001
            log.warning("evento non consegnato: %s", errore)

    for voce in configurazione["telecamere"]:
        # `campionamento_s` è facoltativo e per telecamera: assente o zero
        # vuol dire flusso continuo, cioè quello che faceva prima.
        t = Telecamera(voce["seriale"], voce["ip"], voce["nome"], su_evento,
                       campionamento_s=voce.get("campionamento_s", 0))
        t.seriale_dispositivo = f"ezviz-{voce['seriale'].lower()}"
        telecamere[voce["seriale"]] = t
        if not codice_di(voce["seriale"]):
            log.warning("%s: manca EZVIZ_CODICE_%s nel .env — non potrà "
                        "aprire il flusso", voce["nome"], voce["seriale"])
        if scelte.rileva:
            t.accendi(modello)

    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    ciclo(stato, telecamere, modello)
    return 0


def ciclo(stato: dict[str, Any], telecamere: dict[str, Telecamera], modello) -> None:
    manifest_inviato: set[str] = set()
    visti_prima: dict[str, int] = {}

    while True:
        eseguito = False
        for seriale, telecamera in telecamere.items():
            chiave = stato["chiavi"][seriale]
            device_id = telecamera.seriale_dispositivo
            try:
                if seriale not in manifest_inviato:
                    chiama(stato["endpoint"],
                           f"/api/v1/devices/{device_id}/manifest",
                           manifest(telecamera.nome), chiave)
                    manifest_inviato.add(seriale)
                    log.info("%s: manifest accettato", telecamera.nome)

                # **Quanti fotogrammi ha guardato da un battito all'altro.**
                #
                # Con il rilevamento acceso, zero è un guasto e venti è una
                # casa vuota: senza questo numero le due cose arrivavano alla
                # piattaforma identiche — «acceso», e nient'altro. È successo
                # davvero, con una telecamera puntata contro il sole: muta, e
                # nessun modo di sapere se stesse guardando.
                #
                # Va nel battito e non in un evento perché non è una notizia:
                # è come sta il dispositivo, e quello si racconta a ogni giro.
                visti = telecamera.analizzati
                appena = visti - visti_prima.get(seriale, visti)
                visti_prima[seriale] = visti
                condizione: dict[str, Any] = {"detection_active": telecamera.attiva}
                if telecamera.attiva:
                    condizione["fotogrammi"] = max(0, appena)
                    # **Si dichiara la modalità**, se no quel numero non si sa
                    # leggere: venti fotogrammi per battito sono una casa vuota
                    # con il flusso continuo, e sarebbero impossibili con un
                    # campione ogni trenta secondi — dove zero è la normalità e
                    # non un guasto.
                    if telecamera.campionamento_s:
                        condizione["campionamento_s"] = telecamera.campionamento_s
                    fermo_da = time.monotonic() - telecamera.ultimo_fotogramma
                    if fermo_da > telecamera.silenzio_massimo_s:
                        condizione["flusso_fermo_da_s"] = round(fermo_da)
                        log.error("%s: rilevamento acceso ma nessun fotogramma da "
                                  "%d secondi — il flusso è fermo, non la casa",
                                  telecamera.nome, round(fermo_da))

                risposta = chiama(stato["endpoint"], "/api/v1/battito", {
                    "device_id": device_id,
                    "busy": False,
                    "state": condizione,
                }, chiave)

                azione = risposta.get("action")
                while azione:
                    eseguito = True
                    esito, dettaglio = esegui(stato, telecamera, modello, azione)
                    seguito = chiama(stato["endpoint"], "/api/v1/continue", {
                        "device_id": device_id,
                        "action_id": azione["action_id"],
                        "status": esito,
                        "detail": dettaglio,
                    }, chiave)
                    azione = seguito.get("action")

            except urllib.error.HTTPError as errore:
                log.error("%s: la piattaforma ha rifiutato: HTTP %s", telecamera.nome, errore.code)
                manifest_inviato.discard(seriale)
            except Exception as errore:                             # noqa: BLE001
                log.warning("%s: piattaforma non raggiungibile: %s", telecamera.nome, errore)
                manifest_inviato.discard(seriale)

        # Dopo un'azione si batte subito: un'azione cambia lo stato, e
        # aspettare il giro dopo significa che per venti secondi la pagina
        # racconta il contrario di quello che è appena stato ordinato.
        if not eseguito:
            time.sleep(INTERVALLO_BATTITO_S)


if __name__ == "__main__":
    raise SystemExit(main())
