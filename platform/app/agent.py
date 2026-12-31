"""
Il cervello: costruisce i tool dal manifest del dispositivo, li passa all'LLM
locale e valida quello che il modello decide.

Due principi, entrambi già scritti nelle specifiche e qui applicati:

1. **I tool non sono scritti a mano.** Vengono dal manifest che il dispositivo
   ha inviato (§4). Aggiungere una telecamera o un altro robot non richiede di
   toccare questo file.

2. **Il modello propone, la piattaforma dispone.** Ogni chiamata a un tool viene
   validata prima di uscire di qui: nome esistente, parametri ammessi, e per le
   azioni di movimento un controllo di intenzione. Un modello che sbaglia deve
   produrre una frase, mai un movimento.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import unicodedata
from datetime import datetime
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from . import capacita, luogo, mcp, store
from typing import Any

log = logging.getLogger("domusmind.agente")

BASE_URL = os.environ.get("DOMUSMIND_LLM_URL", "http://127.0.0.1:1234/v1")
MODELLO = os.environ.get("DOMUSMIND_LLM_MODEL", "openai/gpt-oss-20b")

# La chiave con cui ci si presenta al modello.
#
# Il valore predefinito è il segnaposto che LM Studio ignora: finché il modello
# gira in casa non serve nessuna chiave e non si deve essere costretti a
# inventarne una. Serve quando il modello sta altrove.
#
# **Non compare da nessuna parte**: né nelle pagine di amministrazione, che
# mostrano indirizzo e nome del modello ma non questa, né nel registro, né nel
# manifest. È la stessa regola del codice dei cassetti — un segreto che entra in
# un prompt o in una riga di log ha smesso di essere un segreto.
CHIAVE = os.environ.get("DOMUSMIND_LLM_KEY", "local")


#: I modelli che «pensano» prima di rispondere, riconosciuti dal nome.
#:
#: Qwen3 emette token di ragionamento per impostazione predefinita. Misurato il
#: 14 ottobre su Qwen3-8B, con gli strumenti veri del temi: **5,6 s di media con
#: il ragionamento, 2,0 s senza, e la stessa accuratezza** — 4 casi corretti su
#: 6 in entrambi i modi. Non è un compromesso fra velocità e qualità: è tempo
#: speso per niente.
#:
#: E il tempo qui ha un padrone: il robot rinuncia dopo 8 secondi. Con il
#: ragionamento acceso, due casi su sei lo superavano — cioè la risposta arrivava
#: a nessuno.
#:
#: `/no_think` è una convenzione di Qwen e **non è uno standard**: su un altro
#: modello sarebbe testo spurio in coda al prompt di sistema, e nessuno saprebbe
#: perché. Per questo si applica solo a chi lo capisce. Se un domani arriva una
#: famiglia nuova che ragiona, si aggiunge qui.
#:
#: ⚠️ **E non è gratis.** La prima misura diceva «stessa accuratezza», ma era
#: tirata da sei casi che per caso non comprendevano questo:
#:
#: ```
#: « seguimi »   con /no_think  → nessun tool
#:               senza          → follow_me
#: ```
#:
#: Riproducibile, a temperatura zero, su due formulazioni. Spegnere il
#: ragionamento **perde delle chiamate**, e quante non si sa: sei casi non
#: bastano a dirlo, come non bastavano a dire il contrario.
#:
#: Qui non fa danno — «seguimi» lo intercetta il fast-path sul robot e alla
#: piattaforma non arriva mai — e la scelta resta quella giusta per Qwen3,
#: perché *senza* `/no_think` il modello supera gli 8 secondi del robot in due
#: casi su sei. Cioè le due strade hanno un prezzo ciascuna, ed è il motivo per
#: cui un 8B qui resta una riserva e non il cervello principale.
MODELLI_CHE_PENSANO = ("qwen3",)
SPEGNI_IL_RAGIONAMENTO = "\n\n/no_think"


def prompt_di_sistema(contenuto: str) -> str:
    """
    Il prompt di sistema finito, con in coda la richiesta di non ragionare se il
    modello la capisce.

    **In coda al prompt completo, non subito dopo [SYSTEM]**: è dov'è stato
    misurato, e infilarlo in mezzo alle cornici di orario e conoscenza vorrebbe
    dire una posizione diversa da quella provata.

    Passa da qui e non dai due punti che costruiscono i messaggi, perché i punti
    erano due e il terzo che arriverà non si ricorderà di questa regola.
    """
    if any(famiglia in MODELLO.lower() for famiglia in MODELLI_CHE_PENSANO):
        return contenuto + SPEGNI_IL_RAGIONAMENTO
    return contenuto


def _intestazioni() -> dict[str, str]:
    """
    Le intestazioni di ogni chiamata al modello, in un posto solo.

    Erano due posti e non erano d'accordo: `_chiama_llm` mandava
    `Authorization`, `stato_modello` no. Con LM Studio la differenza non si
    vedeva — ignora la chiave — e sarebbe comparsa solo puntando a un fornitore
    vero, nella forma più confondente possibile: la pagina di amministrazione
    che dichiara il modello irraggiungibile mentre il robot ci parla senza
    problemi. Un 401 su `/models` e una generazione che funziona.
    """
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {CHIAVE}",
    }

# Il robot rinuncia dopo 8 secondi (timeout di lettura del suo client): non ha
# senso attendere di più qui, tanto la risposta arriverebbe a nessuno.
TIMEOUT_LLM = float(os.environ.get("DOMUSMIND_LLM_TIMEOUT", "20"))

SYSTEM = """Sei il cervello di un robot di assistenza domestica che parla italiano.

Quando agire:
- Se la persona chiede un'azione che il robot sa fare, chiama il tool corrispondente.
- Se ne chiede **più di una nella stessa frase**, chiama un tool per ciascuna, nell'ordine
  in cui vanno eseguite. Esempio: "vai in cucina e di' che la cena è pronta" sono due
  passi, prima lo spostamento e poi la frase.
- Non spezzare in più passi una richiesta che ne contiene una sola.
- Se chiede un posto che non esiste fra quelli disponibili, NON chiamare nessun tool:
  rispondi a parole dicendo quali posti conosci.
- Se fa una domanda di conoscenza o conversazione, NON chiamare nessun tool che
  faccia **muovere o agire** il robot: rispondi a parole.
- Ma se esiste un tool che **sa** quella cosa — le farmacie aperte, il tempo che
  fa, una ricerca sul web — chiamalo: è lì apposta. Non dire «non ho queste
  informazioni» quando uno strumento ce le ha.

Come parlare — le tue parole vengono **pronunciate ad alta voce**, mai lette:
- Niente formattazione: nessun asterisco, nessun trattino di elenco, nessun titolo,
  nessuna riga a capo. Solo frasi.
- Frasi brevi, una o due. Chi ascolta può avere ottant'anni e non può rileggere.
- Se devi elencare delle cose, dille in una frase separandole con le virgole.
- Non nominare mai i sinonimi delle stanze: servono a te per capire, non a chi
  ascolta. Di' solo il nome principale."""

# I nomi in italiano sono scritti a mano invece di usare `strftime`.
#
# La formattazione localizzata di Python dipende dal locale del processo, che su
# una macchina è impostato e su un'altra no, e quando manca produce "Monday" in
# mezzo a una frase italiana che il robot poi pronuncia ad alta voce. Quattordici
# parole scritte qui valgono più di una dipendenza dall'ambiente.
GIORNI_SETTIMANA = (
    "lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica",
)
MESI = (
    "gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno",
    "luglio", "agosto", "settembre", "ottobre", "novembre", "dicembre",
)


def data_in_parole(quando: datetime | None = None) -> str:
    """
    Che giorno e che ora è, come lo direbbe una persona.

    Serve perché **il modello non ha nessun orologio**. Alla domanda «che ore
    sono?» rispondeva inventando — misurato, «sono le 10:15» a un'ora
    completamente diversa — che è la stessa disinvoltura con cui inventa i
    fatti. Su un sistema che ricorda le medicine, un orario sbagliato detto con
    sicurezza è fra i danni peggiori che può fare.

    Serve anche alla base di conoscenza: una nota che dice «ogni lunedì» o
    «domani» non significa niente per chi non sa che giorno è oggi.
    """
    quando = quando or datetime.now().astimezone()
    return (
        f"{GIORNI_SETTIMANA[quando.weekday()]} "
        f"{quando.day} {MESI[quando.month - 1]} {quando.year}"
    )


def adesso_in_parole(quando: datetime | None = None) -> str:
    quando = quando or datetime.now().astimezone()
    return f"{data_in_parole(quando)}, sono le {quando.strftime('%H:%M')}"


# Le frasi sono **già pronte**, non sono istruzioni di formattazione.
#
# Prima c'era scritto «adesso è lunedì 17 agosto 2026» e basta: il modello
# riscriveva il numero in lettere e sbagliava — «lunedì quindici agosto» il 17.
# Poi gli è stato chiesto di usare le cifre, e ha perso il mese: «oggi è il 17
# del 2026». Un modello da venti miliardi di parametri segue le regole di
# formattazione alla lettera e in modo maldestro, ma **copia bene**. Dargli la
# risposta già scritta toglie di mezzo il passaggio in cui sbaglia.
CORNICE_ORA = """

Adesso è {adesso}. Questa è la data e l'ora vere: usale per rispondere a
domande sul tempo e per capire le note che parlano di giorni o di orari, e non
inventarne mai di diverse.
Se ti chiedono che giorno è, rispondi esattamente: «Oggi è {data}».
Se ti chiedono che ore sono, rispondi esattamente: «Sono le {ora}»."""


# Le note di casa arrivano qui, non nel messaggio dell'utente: sono contesto
# permanente, non una cosa che qualcuno ha appena detto.
#
# La regola finale non è cortesia. Questo modello, interrogato su un fatto che
# non sa, se lo inventa con sicurezza — misurato. Su orari di medicine e numeri
# di telefono, inventare è il guasto peggiore che il sistema possa produrre.
CORNICE_CONOSCENZA = """

Cose da sapere su questa casa e su chi ci vive. Sono state scritte da chi
gestisce il sistema: sono vere e più affidabili di quello che ricordi tu.

{note}

Quando la domanda riguarda una di queste cose, rispondi **usando queste note**.
Se le note non contengono la risposta, dillo con una frase — non inventare
orari, nomi, dosi o numeri che qui non sono scritti."""


# In ambito locale il prompt cambia di tono, non solo di contenuto: il robot
# sta davanti a una cosa e parla di quella. La riga finale è la stessa di
# sempre, perché il difetto da cui difendersi è lo stesso.
CORNICE_LOCALE = """

{corpo}

Rispondi **usando solo quello che c'è scritto qui sopra**. Se la risposta non
c'è, dillo — non inventare numeri, prezzi, misure o caratteristiche."""


# Il caso in cui non si sa davanti a cosa si è. **Non è l'assenza di una
# cornice**: è una cornice che dice di non saperlo. Senza, il modello si
# ritroverebbe senza schede e senza spiegazione, che è la condizione in cui
# ricostruisce a memoria.
CORNICE_SENZA_POSTAZIONE = """

Il robot non sa davanti a cosa si trova, quindi non hai nessuna scheda. Se ti
chiedono di qualcosa che sta in una postazione, dillo e chiedi di essere
portato davanti a quella giusta. **Non cercare la risposta da un'altra parte**:
qui contano solo le schede, e adesso non ne hai.{sempre}"""


def cornice_di_conoscenza(
    note: list[dict[str, Any]],
    dove: str | None = None,
    ambito: str = store.AMBITO_GLOBALE,
) -> str:
    """
    Il blocco da appendere al prompt, o niente se non c'è nulla da dire.

    Le note legate a un luogo si raccontano in modo diverso a seconda di che
    impianto è, e la differenza sta tutta in **cosa si dice di quello che manca**.

    In ambito globale non manca niente: quelle del posto in cui si è vanno in
    cima e dichiarate come tali, così «descrivimi la cucina» trova il materiale
    dove si aspetta di trovarlo, e le altre restano sotto con la loro stanza
    scritta accanto — perché «dove sono le medicine?» chiesto dal soggiorno
    deve continuare a funzionare.

    In ambito locale le altre spariscono, **e il modello viene avvisato che
    sono sparite**. Un filtro che non si dichiara è la ricetta perché il
    modello riempia il vuoto: sa di essere in un'esposizione, sa che le altre
    schede esistono, e la cosa che deve dire è «bisogna andare lì», non un dato
    ricostruito a memoria.
    """
    if not note and ambito != store.AMBITO_LOCALE:
        return ""

    qui, ovunque, altrove = luogo.dividi(note, dove)
    locale = ambito == store.AMBITO_LOCALE

    def elenca(gruppo: list[dict[str, Any]], col_luogo: bool = False) -> str:
        return "\n\n".join(
            (f"[{n['dove']}] " if col_luogo and n.get("dove") else "")
            + f"{n['titolo']}: {n['testo']}"
            for n in gruppo
        )

    blocchi = []

    if locale:
        # In un'esposizione la posizione non è un dettaglio: è **l'argomento**.
        if not luogo_dichiarabile(dove):
            return CORNICE_SENZA_POSTAZIONE.format(
                sempre=(f"\n\nQueste valgono sempre:\n\n{elenca(ovunque)}"
                        if ovunque else "")
            )
        blocchi.append(f"Il robot si trova davanti a: {dove}. "
                       f"Rispondi solo su questo.")
        if qui:
            blocchi.append(elenca(qui))
        else:
            blocchi.append(f"Di «{dove}» però non hai nessuna scheda: dillo, "
                           f"invece di rispondere a memoria.")
        if ovunque:
            blocchi.append("Queste valgono sempre:\n\n" + elenca(ovunque))
        if altrove:
            blocchi.append(
                f"Ci sono altre {len(altrove)} schede, di altre postazioni, e "
                f"**non le hai**. Se ti chiedono di qualcos'altro, dillo e "
                f"proponi di andare lì."
            )
        return CORNICE_LOCALE.format(corpo="\n\n".join(blocchi))

    if qui:
        blocchi.append(f"Il robot adesso è in {dove}. Queste note riguardano "
                       f"{dove}:\n\n{elenca(qui)}")
    if ovunque:
        titolo = "Queste valgono dappertutto:" if qui else ""
        blocchi.append(f"{titolo}\n\n{elenca(ovunque)}".strip())
    if altrove:
        titolo = ("Queste riguardano altri posti, se te lo chiedono:"
                  if qui or ovunque else "")
        blocchi.append(f"{titolo}\n\n{elenca(altrove, col_luogo=True)}".strip())

    return CORNICE_CONOSCENZA.format(note="\n\n".join(blocchi))


def luogo_dichiarabile(dove: str | None) -> bool:
    """
    Vero se `dove` è un posto vero e non uno dei modi di dire «non lo so».

    «in movimento» è una posizione dichiarata dal robot, non un luogo: in
    un'esposizione vuol dire che sta camminando fra una postazione e l'altra, e
    trattarlo come una postazione produrrebbe un robot che parla dell'auto
    chiamata «in movimento».
    """
    return bool(dove) and dove != IN_MOVIMENTO


# Il valore convenzionale con cui il dispositivo dice «mi sto spostando».
# Deve combaciare con `Dove.IN_MOVIMENTO` sul robot: è il terzo stato possibile
# della posizione, distinto tanto da una stanza quanto da «non lo so».
IN_MOVIMENTO = "in movimento"


def cornice_di_stato(stato: dict[str, Any]) -> str:
    """
    Come sta il dispositivo, in una riga, davanti al modello.

    **Non è una capacità, ed è il punto.** «Dove sei?» e «quanta batteria hai?»
    non hanno bisogno di uno strumento: la risposta è già in casa, arrivata con
    l'ultimo battito. Metterla nel prompt costa qualche decina di token e
    toglie al modello un'occasione di sbagliare — un tool in meno da scegliere,
    un giro di rete in meno, nessuna attesa.

    **La posizione ignota si dice, non si tace.** Un robot in corridoio non è in
    nessuna stanza, e omettere la riga lascerebbe il modello libero di
    ricostruirla dalla conversazione — cioè di inventarla, che è precisamente il
    difetto che questo progetto insegue da mesi.
    """
    if not stato:
        return ""

    righe = []

    if "location" in stato:
        dove = stato["location"]
        righe.append(
            # La frase pronta, non il dato grezzo. Con «Adesso il robot si
            # trova in home base» il modello rispondeva «sono al centro della
            # casa, nella zona di ingresso»: prendeva il nome della posizione
            # per un'indicazione approssimativa e la riscriveva a modo suo.
            # È lo stesso difetto dell'orologio — che inventava le date finché
            # non gli si è data la frase esatta — e ha lo stesso rimedio.
            "Adesso il robot **si sta spostando** da una stanza all'altra. "
            "Se ti chiedono dove sei, rispondi esattamente: «Mi sto spostando»."
            if dove == IN_MOVIMENTO
            else f"Adesso il robot si trova nella posizione chiamata «{dove}». "
            f"Questo nome viene dalla mappa della casa ed è quello vero: "
            f"non sostituirlo con un altro e non descriverlo a parole tue. "
            f"Se ti chiedono dove sei, rispondi esattamente: «Sono in {dove}»."
            if dove
            else "Adesso il robot **non sa in quale stanza si trova**: è stato "
                 "acceso lontano dalla base, oppure un viaggio è stato "
                 "interrotto. Se te lo chiedono, rispondi esattamente: «Non so "
                 "dire in che stanza mi trovo». Non tirare a indovinare e non "
                 "dedurlo dalla conversazione."
        )

    batteria = stato.get("batteria")
    if batteria is not None:
        carica = " ed è in carica" if stato.get("in_carica") else ""
        righe.append(f"La batteria è al {batteria} per cento{carica}.")

    if not righe:
        return ""
    return "\n\n" + "\n".join(righe)

# Gli stessi verbi del fast-path sul robot. La duplicazione è voluta: là servono
# a *riconoscere* un comando, qui a *rifiutare* un'azione che il modello ha
# scelto senza che nessuno gliel'abbia chiesta. Sono due controlli indipendenti,
# ed è un bene che restino tali.
# Il verbo "segui" da solo **non** c'è, di proposito: "segui la ricetta" non
# chiede al robot di camminare. Le richieste vere di essere seguiti stanno in
# FORME_DI_SEGUIMENTO, come locuzioni intere.
#
# Il criterio generale: un verbo entra qui solo se, da solo, indica quasi
# sempre una richiesta di movimento rivolta al robot.
# Azioni di categoria `movement` che **non spostano il robot**: gira sul posto,
# inclina la testa. Restano fuori dalla guardia sull'intenzione di movimento
# perché il danno da cui quella guardia difende — il robot che parte per la casa
# su una frase di cortesia — qui non può accadere.
#
# L'elenco è per nome e non per categoria di proposito: una capacità nuova entra
# qui solo se qualcuno ci pensa su, che è la garanzia giusta per una lista di
# eccezioni a un controllo di sicurezza.
MOVIMENTI_SUL_POSTO = frozenset({"turn_by", "tilt_head"})

# ⚠️ **Questa lista si scopre usandola, non pensandoci.** Il 16 ottobre
# «ritorna alla base di ricarica» è stata rifiutata: c'era `torna`, non
# `ritorna`, e il confronto è su parola intera. Il modello aveva fatto la cosa
# giusta — `goto_location` con `home base` — ed è stata la guardia a scartarla.
#
# Il difetto è doppiamente fastidioso perché **il messaggio manda a cercare
# altrove**: chi parla sente «non ho capito bene cosa vuoi che faccia» e prova
# a riformulare la stanza, mentre il problema era il verbo. Sono servite tre
# frasi prima di azzeccarne una.
VERBI_DI_MOVIMENTO = (
    "vai va andiamo andare portami porta portaci accompagnami accompagna "
    "spostati muoviti vieni torna ritorna rientra raggiungi recati dirigiti "
    "avvicinati allontanati seguimi fermati "
    "ferma stop alt basta"
).split()

# Chiedere al robot di seguirti è una richiesta di movimento, ma spesso non usa
# nessuno dei verbi qui sopra.
#
# Trovato aggiungendo `follow_me`: il modello sceglieva correttamente il tool su
# «vienimi dietro» e «resta con me», e il guard lo scartava perché cercava
# "vai", "portami", "accompagnami". La rete di sicurezza era rimasta indietro
# rispetto a ciò che il robot sa fare — **ogni capacità nuova va guardata anche
# da qui**, non solo dal manifest.
#
# Sono locuzioni intere e non il verbo isolato: "segue" da solo comparirebbe in
# "il cane mi segue sempre", che non chiede niente a nessuno.
FORME_DI_SEGUIMENTO = [
    "seguimi", "vienimi dietro", "stammi dietro", "vieni con me",
    "resta con me", "stai con me", "vieni dietro di me",
]


@dataclass
class Decisione:
    """Cosa l'agente ha deciso per questo turno."""
    say: str | None = None
    # I passi da eseguire, in ordine. Zero (solo parole), uno (il caso di gran
    # lunga più frequente) o pochi: una sequenza.
    passi: list[dict[str, Any]] = field(default_factory=list)
    # Perché un'azione proposta dal modello è stata scartata. Serve nei log:
    # senza, un rifiuto e un modello che non ha proposto niente si assomigliano.
    scartata: str | None = None
    storico: list[dict[str, Any]] = field(default_factory=list)


# ── costruzione dei tool dal manifest ──────────────────────────────────────

# Il tool con cui il modello dichiara una sequenza invece di una singola azione.
#
# **Non è la strada che avevamo previsto.** Il protocollo OpenAI permette più
# `tool_calls` in una risposta sola, e sarebbe stato il modo naturale: misurato
# su gpt-oss-20b, però, il modello ne emette **sempre una** — con e senza
# `parallel_tool_calls`. A «vai in cucina e di' che la cena è pronta» restituiva
# solo lo spostamento, e la seconda metà spariva di nuovo, stavolta un piano
# più in là.
#
# Chiedere il piano per intero, come un oggetto, è più robusto e in fondo più
# onesto: la sequenza diventa una cosa che si può leggere, mostrare, salvare e
# rieseguire, invece di una proprietà emergente di quante chiamate ha prodotto
# il modello. È anche la stessa forma che avranno le skill.
NOME_PIANO = "plan"

# Il tool con cui si richiama a voce un piano già scritto e salvato.
NOME_RICHIAMO = "run_plan"

# Quante lettere deve avere una parola perché il fatto che compaia nel nome del
# piano conti come un riferimento. Sotto questa soglia sono articoli e
# preposizioni, che compaiono ovunque e non dicono niente.
LUNGHEZZA_MINIMA_PAROLA = 4


def _tool_piano(manifest: dict[str, Any], contesto: dict[str, Any]) -> dict[str, Any]:
    """
    Un passo è volutamente **piatto**: `action` più i parametri possibili di
    tutte le capacità, tutti facoltativi. Uno schema con un ramo per azione
    sarebbe più preciso e, su un modello da venti miliardi di parametri, meno
    affidabile. I parametri di troppo non fanno danno: la validazione di ogni
    passo li scarta prima che arrivino al robot.
    """
    azioni = [c["name"] for c in manifest.get("capabilities", [])]
    passo = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "description": "Quale azione eseguire in questo passo",
                "enum": azioni,
            },
            "location": {
                "type": "string",
                "description": "Solo per le azioni che portano il robot da qualche parte",
                "enum": list(contesto.get("locations", [])),
            },
            "text": {
                "type": "string",
                "description": "Solo per l'azione say: la frase da pronunciare",
            },
        },
        "required": ["action"],
    }

    return {
        "type": "function",
        "function": {
            "name": NOME_PIANO,
            "description": (
                "Esegue più azioni una dopo l'altra. Usalo SOLO quando la persona "
                "chiede più di una cosa nella stessa frase, per esempio andare da "
                "qualche parte e poi dire qualcosa una volta arrivato. Per una "
                "richiesta sola usa direttamente il tool di quell'azione."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "steps": {
                        "type": "array",
                        "description": "I passi, nell'ordine in cui vanno eseguiti",
                        "items": passo,
                    }
                },
                "required": ["steps"],
            },
        },
    }


def _espandi_piano(chiamata: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None]:
    """Trasforma la chiamata a `plan` in chiamate normali, una per passo."""
    try:
        argomenti = json.loads(chiamata.get("function", {}).get("arguments") or "{}")
    except json.JSONDecodeError:
        return [], "piano non interpretabile"

    passi = argomenti.get("steps")
    if not isinstance(passi, list) or not passi:
        return [], "piano senza passi"

    chiamate = []
    for passo in passi:
        if not isinstance(passo, dict) or not passo.get("action"):
            return [], "un passo del piano non dice quale azione eseguire"
        nome = passo["action"]
        resto = {k: v for k, v in passo.items() if k != "action" and v is not None}
        chiamate.append({"function": {"name": nome, "arguments": json.dumps(resto)}})

    return chiamate, None


def _tool_richiamo(piani: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": NOME_RICHIAMO,
            "description": (
                "Esegue un piano già pronto, chiamandolo per nome. Usalo quando la "
                "persona nomina una di queste procedure invece di elencare le azioni."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "nome": {
                        "type": "string",
                        "description": "Il nome esatto del piano da eseguire",
                        "enum": [p["nome"] for p in piani],
                    }
                },
                "required": ["nome"],
            },
        },
    }


def nomina_il_piano(utterance: str, nome: str) -> bool:
    """
    Vero se in quello che è stato detto c'è davvero un riferimento a quel piano.

    È la stessa guardia dell'intenzione di movimento, applicata a un caso nuovo.
    Un piano salvato può contenere spostamenti, e la validazione dei piani
    salvati non controlla l'intenzione — giustamente, perché per un compito
    programmato l'intenzione l'ha messa chi lo ha programmato. Ma richiamato a
    voce il piano torna a dipendere da cosa ha capito il modello, e senza questo
    controllo «come stai?» potrebbe far partire la ronda.

    Il criterio è che almeno una parola significativa del nome sia stata
    pronunciata: «fai il promemoria delle medicine» supera, «come stai» no.
    """
    detto = set(_normalizza(utterance).split())
    parole = [
        p for p in _normalizza(nome).split() if len(p) >= LUNGHEZZA_MINIMA_PAROLA
    ]
    if not parole:
        return False
    return any(parola in detto for parola in parole)


def costruisci_messaggi(
    utterance: str,
    storico: list[dict[str, Any]] | None = None,
    note: list[dict[str, Any]] | None = None,
    stato: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """
    I messaggi da mandare al modello, **in quest'ordine**.

    L'ordine non è una questione di eleganza: è quello che ha prodotto una
    risposta falsa in casa. Con lo stato in cima al prompt di sistema —
    insieme a istruzioni, orologio e note — succedeva questo:

    ```
    10:01:40  la navigazione si interrompe → posizione: sconosciuta
    10:01:43  «dove sei ora?» → «Sono in soggiorno.»
    ```

    Il modello copiava dallo **storico**, dove due minuti prima aveva davvero
    detto «sono in soggiorno». Il prompt gli intimava già di non dedurre la
    posizione dalla conversazione, e non è bastato: la riga dello stato stava
    a molte righe di distanza, la frase vecchia era lì accanto alla domanda.

    Quindi lo stato viene **dopo lo storico**, immediatamente prima della frase
    dell'utente: a parità di parole, l'ultima cosa letta pesa di più. È lo
    stesso motivo per cui alle persone si ripete l'informazione importante alla
    fine, non all'inizio.

    Restano nel prompt di sistema le cose che **non cambiano** durante una
    conversazione — chi è, come parlare, l'orologio, le note di casa — e che
    quindi non hanno niente da cui essere smentite.
    """
    messaggi: list[dict[str, Any]] = [{
        "role": "system",
        "content": prompt_di_sistema(
            SYSTEM
            + CORNICE_ORA.format(
                adesso=adesso_in_parole(),
                data=data_in_parole(),
                ora=datetime.now().astimezone().strftime("%H:%M"),
            )
            + cornice_di_conoscenza(
                note or [], (stato or {}).get("location"), store.ambito()
            )
        ),
    }]
    messaggi += storico or []

    adesso = cornice_di_stato(stato or {}).strip()
    if adesso:
        messaggi.append({"role": "system", "content": adesso})

    messaggi.append({"role": "user", "content": utterance})
    return messaggi


#: Cosa si dice al modello quando deve rispondere **su un posto solo**.
#:
#: Non è l'ambito locale globale del sistema: quello è un interruttore che
#: resta, e una visita guidata che dovesse ricordarsi di rimetterlo com'era il
#: giorno che si interrompe a metà lascerebbe l'impianto in modalità
#: esposizione. Questo vale per **una domanda sola**, e non tocca niente.
CORNICE_SOLO_QUI = (
    "\n\nStai rispondendo a chi è in piedi accanto a te, in «{dove}», e la "
    "domanda riguarda questo posto. Rispondi **solo** con quello che è scritto "
    "qui sopra su «{dove}». Se la risposta non c'è, dillo in una frase: «questo "
    "non lo so» — non cercarla altrove e non ricostruirla. Due frasi al massimo, "
    "da dire ad alta voce."
)


def rispondi_sul_posto(domanda: str, dove: str | None) -> str | None:
    """
    Una risposta parlata, tratta **solo dalla conoscenza di questo posto**.

    Nessuno strumento, nessuna azione, nessuno storico: al modello arriva la
    domanda e le note del luogo, e quello che torna è testo da dire. È
    volutamente il giro più corto che esista in questo sistema — un passo di
    piano che aspetta una persona in piedi non può permettersi di più, e
    soprattutto **non deve poter decidere niente**: qui il modello parla, non
    agisce.

    `None` se non c'è niente da dire: chi chiama lo tratta come un passo che
    non produce nessuna frase, invece di far pronunciare al robot una scusa
    generata.
    """
    domanda = (domanda or "").strip()
    if not domanda:
        return None

    note = luogo.visibili(store.note(), dove) if dove else store.note()
    if not note:
        log.info("informazioni_qui: nessuna nota per «%s»", dove)
        return None

    messaggi = [
        {"role": "system",
         "content": prompt_di_sistema(
             SYSTEM
             + cornice_di_conoscenza(note, dove, store.AMBITO_LOCALE)
             + CORNICE_SOLO_QUI.format(dove=dove or "questo posto"))},
        {"role": "user", "content": domanda},
    ]
    try:
        risposta = _chiama_llm(messaggi, tools=[])
    except Exception as errore:
        log.warning("informazioni_qui: il modello non ha risposto: %s", errore)
        return None
    return per_la_voce(risposta.get("content"))


def costruisci_tools(
    manifest: dict[str, Any],
    piani: list[dict[str, Any]] | None = None,
    contenuti: list[dict[str, Any]] | None = None,
    senza_postazione: bool = False,
) -> list[dict[str, Any]]:
    contesto = dict(manifest.get("context", {}))

    # I contenuti multimediali sono **l'unico pezzo di contesto che il
    # dispositivo non può dichiarare**: la libreria sta qui, e il robot riceve
    # un nome che poi si fa risolvere. Arriva per la stessa porta delle stanze
    # — `enum_from_context` — perché è lo stesso problema: che il modello possa
    # nominare solo cose che esistono davvero.
    if contenuti is not None:
        contesto["media"] = [c["nome"] for c in contenuti]
        # Dove sta ciascuno, in prosa accanto al parametro. Serve perché «metti
        # una foto» detto in cucina scelga la foto della cucina: il modello non
        # ha bisogno che le altre spariscano, ha bisogno di sapere di chi sono.
        contesto["media_luoghi"] = {
            c["nome"]: c["dove"] for c in contenuti if c.get("dove")
        }

    tools = []

    for cap in manifest.get("capabilities", []):
        parametri = _espandi_contesto(cap.get("parameters", {}), contesto)
        if _senza_valori_possibili(parametri):
            # Un attrezzo che non si può chiamare in nessun modo legittimo non
            # si offre: il robot senza mappa non deve poter «andare», e finché
            # la libreria è vuota non c'è niente da riprodurre. Offrirlo lo
            # stesso significa invitare il modello a inventare l'argomento.
            continue
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": cap["name"],
                    "description": cap.get("description", ""),
                    "parameters": parametri,
                },
            }
        )

    # In fondo, dopo le azioni vere: il modello deve vederlo come l'eccezione
    # che è. Con una capacità sola non c'è niente da mettere in sequenza.
    if len(tools) > 1:
        tools.append(_tool_piano(manifest, contesto))

    if piani:
        tools.append(_tool_richiamo(piani))

    # Gli strumenti MCP di **sola lettura** stanno qui, davanti al modello.
    # Quelli che scrivono no: restano disponibili ai piani, come `send_email`.
    #
    # Tranne in un caso: ambito locale **senza sapere dove si è**. Lì il robot
    # non può fare il suo mestiere — parlare della postazione davanti a cui
    # sta — e lasciargli la ricerca sul web produce una cosa che ha la forma di
    # una risposta e parla d'altro. Misurato: a «quanti cavalli ha» senza
    # postazione ha cercato su internet e risposto cos'è un cavallo vapore,
    # citando la fonte. Nel prompt c'era scritto di non farlo, e non è bastato:
    # una regola che deve reggere si scrive nel codice, non si chiede.
    if senza_postazione:
        return tools

    # **Il registro di casa, in sola lettura.**
    #
    # Sta accanto agli strumenti MCP e non fra le capacità della piattaforma,
    # ed è la stessa distinzione di sempre: quelle *scrivono* e restano ai
    # piani, questo *legge* e il suo risultato serve a formulare una risposta.
    # «Cosa è successo stanotte» è una domanda, non un ordine.
    tools.append({
        "type": "function",
        "function": {
            "name": "cosa_e_successo",
            "description": (
                "Elenca quello che i dispositivi di casa hanno segnalato in un "
                "certo periodo: presenze, persone a terra, regole scattate, "
                "cassetti, risposte date. Usalo quando ti chiedono com'è andata "
                "la notte, cosa è successo oggi, o se è successo qualcosa. "
                "**Riporta quello che torna senza aggiungere rassicurazioni**: "
                "se non c'è nulla, la risposta è che non c'è nulla."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "periodo": {
                        "type": "string",
                        "enum": list(PERIODI_CRONACA),
                        "description": "Quale intervallo di tempo",
                    },
                },
                "required": ["periodo"],
            },
        },
    })

    for strumento in mcp.davanti_al_modello():
        tools.append({
            "type": "function",
            "function": {
                "name": strumento["name"],
                "description": strumento["description"],
                "parameters": strumento["parameters"],
            },
        })

    return tools


def _senza_valori_possibili(parametri: dict[str, Any]) -> bool:
    """
    Vero se un parametro **obbligatorio** ha un elenco di valori vuoto.

    Capita quando il contesto da cui l'elenco viene non ha niente dentro: un
    robot che non ha ancora mandato la mappa, una libreria di contenuti a cui
    nessuno ha aggiunto niente. Non è un errore, è una casa in cui quella cosa
    ancora non si può fare.
    """
    proprieta = parametri.get("properties", {})
    return any(
        isinstance(proprieta.get(nome), dict)
        and proprieta[nome].get("enum") == []
        for nome in parametri.get("required", [])
    )


def _espandi_contesto(parametri: dict[str, Any], contesto: dict[str, Any]) -> dict[str, Any]:
    """
    Sostituisce `enum_from_context` con i valori reali del dispositivo (§4).

    È il meccanismo che impedisce al modello di inventarsi una stanza: l'enum
    contiene solo posti che esistono davvero su *questa* mappa. Gli alias
    finiscono nella descrizione, perché la gente non chiama le stanze con il
    nome scritto sulla mappa.
    """
    parametri = json.loads(json.dumps(parametri))  # copia, non tocchiamo il manifest
    alias = contesto.get("aliases", {})

    for nome, schema in parametri.get("properties", {}).items():
        chiave = schema.pop("enum_from_context", None)
        if not chiave:
            continue

        valori = contesto.get(chiave, [])
        schema["enum"] = valori

        sinonimi = [
            f"{forma} = {location}"
            for location, forme in alias.items()
            if location in valori
            for forma in forme
        ]
        if sinonimi:
            schema["description"] = (
                f"{schema.get('description', '')}. Sinonimi accettati: {', '.join(sinonimi)}"
            ).strip(". ")

        # Stesso posto, altra materia: dove sta ciascun contenuto. Se qualcuno
        # non ha un luogo non compare, e va bene — vuol dire «ovunque», che è
        # il caso normale e non serve dirlo.
        luoghi_media = contesto.get("media_luoghi") or {}
        appartenenze = [f"{n} → {d}" for n, d in luoghi_media.items() if n in valori]
        if chiave == "media" and appartenenze:
            schema["description"] = (
                f"{schema.get('description', '')}. Dove appartiene ciascuno: "
                f"{'; '.join(appartenenze)}. Se non te ne nominano uno preciso, "
                f"preferisci quelli del posto in cui il robot si trova adesso"
            ).strip(". ")

    return parametri


# ── decisione ──────────────────────────────────────────────────────────────

def decidi(
    utterance: str,
    manifest: dict[str, Any] | None,
    storico: list[dict[str, Any]] | None = None,
    note: list[dict[str, Any]] | None = None,
    piani: list[dict[str, Any]] | None = None,
    stato: dict[str, Any] | None = None,
    contenuti: list[dict[str, Any]] | None = None,
) -> Decisione:
    if manifest is None:
        return Decisione(say="Non so ancora cosa sono capace di fare. Riprova fra poco.")

    senza_postazione = (
        store.ambito() == store.AMBITO_LOCALE
        and not luogo_dichiarabile((stato or {}).get("location"))
    )
    tools = costruisci_tools(manifest, piani, contenuti, senza_postazione)
    messaggi = costruisci_messaggi(utterance, storico, note, stato)

    try:
        risposta = _chiama_llm(messaggi, tools)
    except Exception as errore:
        log.warning("LLM non raggiungibile: %s", errore)
        return Decisione(say="Non riesco a pensare in questo momento. Riprova fra poco.")

    testo = (risposta.get("content") or "").strip() or None
    chiamate = risposta.get("tool_calls") or []

    # Uno strumento MCP di lettura non è un'azione da mandare a un dispositivo:
    # si esegue qui e il suo risultato torna al modello, che con quello formula
    # la risposta. È l'unico punto del sistema in cui il modello viene
    # interpellato due volte per una frase sola.
    if len(chiamate) == 1 and mcp.esiste(chiamate[0].get("function", {}).get("name", "")):
        return _con_strumento_esterno(chiamate[0], utterance, messaggi, storico)

    # Il registro di casa: si legge qui, senza uscire dalla macchina, e poi
    # segue la stessa strada di uno strumento esterno. Il modello riceve i fatti
    # già contati e li racconta — non li deduce.
    if len(chiamate) == 1 and chiamate[0].get("function", {}).get("name") == NOME_CRONACA:
        return _con_la_cronaca(chiamate[0], utterance, messaggi, storico)

    # Una chiamata a `plan` non è un'azione: è l'elenco delle azioni.
    if len(chiamate) == 1 and chiamate[0].get("function", {}).get("name") == NOME_PIANO:
        chiamate, guasto = _espandi_piano(chiamate[0])
        if guasto:
            log.warning("piano scartato: %s", guasto)

    # Neanche `run_plan` è un'azione: è il nome di un elenco già scritto. I suoi
    # passi non ripassano dalla validazione delle proposte del modello — li ha
    # scritti una persona — ma dalla rivalidazione contro il manifest di adesso.
    if len(chiamate) == 1 and chiamate[0].get("function", {}).get("name") == NOME_RICHIAMO:
        return _richiama_piano(chiamate[0], utterance, manifest, piani or [], storico)

    passi, motivo = _valida_sequenza(chiamate, utterance, manifest)
    azione = passi[0] if passi else None

    say = per_la_voce(testo)
    if azione is not None:
        # `say` è l'unica azione il cui effetto **è** parlare, e il testo libero
        # del modello le si sovrapporrebbe: due frasi di fila, o la battuta
        # finale anticipata alla partenza. Vince sempre l'azione.
        if any(passo["name"] == "say" for passo in passi):
            say = None
        # Ma la partenza non deve essere muta: se il primo passo è un
        # movimento, va annunciato comunque. «Va bene, andiamo in cucina»,
        # cammina, e all'arrivo la frase vera.
        if azione["name"] != "say":
            say = say or frase_di_conferma(azione)
    elif motivo is not None:
        say = say or "Non ho capito bene cosa vuoi che faccia."

    # Nello storico va **quello che il robot ha effettivamente detto**, mai una
    # stringa vuota.
    #
    # Registrare "" quando il modello chiama un tool è costato un errore vero:
    # dopo «portami dove si dorme» → camera, alla richiesta «vai dove si mangia»
    # il modello ha risposto di nuovo camera. Vedeva due domande simili separate
    # da una risposta vuota, e ha ripetuto. Una trascrizione che non dice cosa
    # è successo è peggio di nessuna trascrizione.
    nuovo_storico = (storico or []) + [
        {"role": "user", "content": utterance},
        {"role": "assistant", "content": say or "(nessuna risposta)"},
    ]

    return Decisione(say=say, passi=passi, scartata=motivo, storico=nuovo_storico)


# Quanti passi al massimo può contenere una sequenza.
#
# Non è una limitazione dell'esecuzione ma una difesa: un modello che si mette a
# pianificare produce elenchi lunghi con la stessa disinvoltura con cui inventa
# date. Quattro passi coprono qualunque frase che una persona dica in una volta
# sola; le sequenze vere e lunghe saranno skill scritte da un umano, non
# improvvisate.
MAX_PASSI = 4


def _con_strumento_esterno(
    chiamata: dict[str, Any],
    utterance: str,
    messaggi: list[dict[str, Any]],
    storico: list[dict[str, Any]] | None,
) -> Decisione:
    """
    Esegue uno strumento MCP e fa rispondere il modello con quello che ha letto.

    Il secondo giro costa un'altra chiamata al modello — sui tre secondi, contro
    gli otto di timeout del robot — ed è il prezzo di questa funzione. Se un
    giorno diventasse stretto, la strada non è tagliare il giro ma dire al robot
    di aspettare: una risposta lenta è meglio di una inventata.
    """
    funzione = chiamata.get("function", {})
    nome = funzione.get("name", "")
    try:
        argomenti = json.loads(funzione.get("arguments") or "{}")
    except json.JSONDecodeError:
        argomenti = {}

    riuscito, risultato = mcp.esegui(nome, argomenti)
    log.info("MCP %s(%s) → %s", nome, argomenti, risultato[:120].replace("\n", " "))

    if not riuscito:
        say = "Non riesco a consultare quel servizio in questo momento."
        return Decisione(
            say=say,
            scartata=risultato,
            storico=(storico or []) + [
                {"role": "user", "content": utterance},
                {"role": "assistant", "content": say},
            ],
        )

    return _secondo_giro(chiamata, risultato, utterance, messaggi, storico)


#: Il nome con cui il modello chiede il registro di casa.
NOME_CRONACA = "cosa_e_successo"

#: I periodi che il modello può chiedere.
#:
#: Ricopiati da [cronaca.PERIODI] invece di importarli: `cronaca` usa `store`,
#: `agent` usa `cronaca` solo qui dentro, e un import in cima creerebbe un anello
#: fra moduli per una lista di quattro parole. Il valore va tenuto uguale, e la
#: prova `test_i_periodi_del_modello_sono_quelli_veri` se ne accorge se diverge.
PERIODI_CRONACA = ("stanotte", "oggi", "ieri", "ultima ora")


def _con_la_cronaca(
    chiamata: dict[str, Any],
    utterance: str,
    messaggi: list[dict[str, Any]],
    storico: list[dict[str, Any]] | None,
) -> Decisione:
    """
    «Cosa è successo stanotte?»

    **I fatti li conta la piattaforma**, e al modello arriva già l'elenco: ore,
    dispositivi, quante volte. Il suo lavoro è dirlo in una frase, non dedurlo —
    ed è la ragione per cui questo passa da qui invece di mettere gli eventi nel
    prompt e sperare. Se il secondo giro non riesce, si legge l'elenco così
    com'è: goffo e vero.
    """
    from . import cronaca

    try:
        argomenti = json.loads(chiamata.get("function", {}).get("arguments") or "{}")
    except json.JSONDecodeError:
        argomenti = {}

    periodo = argomenti.get("periodo", "stanotte")
    if periodo not in cronaca.PERIODI:
        periodo = "stanotte"

    racconto = cronaca.raccogli(periodo)

    # **Se non c'è niente da raccontare, non si fa raccontare a nessuno.**
    #
    # Il modello serve a trasformare un elenco in una frase, e senza elenco non
    # ha materiale: interrogato su una notte vuota ha risposto «non è stato
    # registrato alcun evento», che è falso — di eventi ce n'erano sette, solo
    # nessuno di quelli che contano. Aveva compresso via la parte che rendeva
    # vera la frase, ed è la cosa che una compressione fa quando non ha niente
    # da comprimere.
    if racconto.vuota:
        say = cronaca.niente_da_dire(racconto)
        log.info("cronaca(%s): vuota, rispondono i fatti", periodo)
        return Decisione(
            say=say,
            storico=(storico or []) + [
                {"role": "user", "content": utterance},
                {"role": "assistant", "content": say},
            ],
        )

    testo = cronaca.in_parole(racconto)
    log.info("cronaca(%s) → %d voci", periodo, len(racconto.voci))
    return _secondo_giro(chiamata, testo, utterance, messaggi, storico)


def _secondo_giro(
    chiamata: dict[str, Any],
    risultato: str,
    utterance: str,
    messaggi: list[dict[str, Any]],
    storico: list[dict[str, Any]] | None,
) -> Decisione:
    """
    Il modello parla una seconda volta, avendo davanti quello che si è letto.

    Uno solo per tutti gli strumenti di lettura — quelli di qualcun altro e
    quelli di casa: due percorsi per la stessa cosa sarebbero due percorsi che
    possono divergere sul punto che conta, cioè cosa succede quando il modello
    non risponde.
    """
    seguito = messaggi + [
        {"role": "assistant", "content": None, "tool_calls": [chiamata]},
        {
            "role": "tool",
            "tool_call_id": chiamata.get("id", "1"),
            "content": risultato,
        },
    ]
    try:
        risposta = _chiama_llm(seguito, [])
    except Exception as errore:
        log.warning("secondo giro fallito: %s", errore)
        # Il dato c'è ma il modello non l'ha saputo confezionare: meglio dirlo
        # grezzo che tacere. Chi ascolta preferisce una frase goffa a niente.
        return Decisione(say=per_la_voce(risultato))

    say = per_la_voce((risposta.get("content") or "").strip()) or per_la_voce(risultato)
    return Decisione(
        say=say,
        storico=(storico or []) + [
            {"role": "user", "content": utterance},
            {"role": "assistant", "content": say or "(nessuna risposta)"},
        ],
    )


def _richiama_piano(
    chiamata: dict[str, Any],
    utterance: str,
    manifest: dict[str, Any],
    piani: list[dict[str, Any]],
    storico: list[dict[str, Any]] | None,
) -> Decisione:
    def rispondi(say: str, motivo: str | None = None) -> Decisione:
        return Decisione(
            say=say,
            passi=[],
            scartata=motivo,
            storico=(storico or []) + [
                {"role": "user", "content": utterance},
                {"role": "assistant", "content": say},
            ],
        )

    try:
        argomenti = json.loads(chiamata.get("function", {}).get("arguments") or "{}")
    except json.JSONDecodeError:
        return rispondi("Non ho capito quale procedura vuoi.", "richiamo illeggibile")

    nome = argomenti.get("nome")
    piano = next((p for p in piani if p["nome"] == nome), None)
    if piano is None:
        return rispondi("Non conosco quella procedura.", f"piano inesistente: {nome}")

    if not nomina_il_piano(utterance, piano["nome"]):
        return rispondi(
            "Non ho capito bene cosa vuoi che faccia.",
            f"«{utterance}» non nomina il piano «{piano['nome']}»",
        )

    passi, motivo = valida_passi_salvati(json.loads(piano["passi"]), manifest)
    if motivo:
        log.warning("piano «%s» non eseguibile: %s", piano["nome"], motivo)
        return rispondi(
            "Quella procedura non è più eseguibile.", f"{piano['nome']}: {motivo}"
        )

    # Se il piano parla già di suo, non gli si mette davanti un annuncio.
    say = None if any(p["name"] == "say" for p in passi) else f"Va bene, {piano['nome'].lower()}."
    return Decisione(
        say=say,
        passi=passi,
        storico=(storico or []) + [
            {"role": "user", "content": utterance},
            {"role": "assistant", "content": say or f"(esegue {piano['nome']})"},
        ],
    )


def _valida_sequenza(
    chiamate: list[dict[str, Any]],
    utterance: str,
    manifest: dict[str, Any],
) -> tuple[list[dict[str, Any]], str | None]:
    """
    Valida **tutti** i passi prima che il robot ne esegua uno.

    Il criterio è tutto-o-niente, di proposito. Eseguire i passi buoni e
    scartare quello sbagliato cambia il senso di quello che è stato chiesto
    senza dirlo a nessuno: «vai in cucina e fai una foto» che diventa solo la
    foto è peggio di un onesto "non ho capito". In una casa, un robot
    prevedibile vale più di un robot che si arrangia.
    """
    if not chiamate:
        return [], None

    if len(chiamate) > MAX_PASSI:
        return [], f"sequenza troppo lunga: {len(chiamate)} passi"

    passi: list[dict[str, Any]] = []
    for posizione, chiamata in enumerate(chiamate, start=1):
        passo, motivo = _valida(chiamata, utterance, manifest)
        if passo is None:
            return [], f"passo {posizione} di {len(chiamate)}: {motivo}"
        passi.append(passo)

    return passi, None


def _valida(
    chiamata: dict[str, Any],
    utterance: str,
    manifest: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Prima delle due validazioni previste da §4. La seconda è sul robot."""
    funzione = chiamata.get("function", {})
    nome = funzione.get("name")

    capability = next(
        (c for c in manifest.get("capabilities", []) if c["name"] == nome), None
    )
    if capability is None:
        return None, f"tool inesistente: {nome}"

    try:
        argomenti = json.loads(funzione.get("arguments") or "{}")
    except json.JSONDecodeError:
        return None, f"argomenti non interpretabili: {funzione.get('arguments')!r}"

    # Le azioni che portano il robot **altrove** richiedono che qualcuno abbia
    # davvero chiesto di muoversi. Misurato sul banco di prova: un modello
    # piccolo chiama follow_me su "come ti chiami?". Non è una possibilità
    # teorica.
    #
    # Non tutte le azioni di categoria `movement` però portano il robot altrove.
    # Girarsi sul posto e inclinare la testa lo lasciano **esattamente dove
    # sta**: non può perdersi, non può andare addosso a nessuno, non può
    # attraversare la casa mentre qualcuno dorme. Applicare loro la stessa
    # guardia le rendeva inservibili — «guarda per terra» e «girati» non
    # contengono nessun verbo di spostamento, e infatti venivano scartate
    # entrambe.
    #
    # Il criterio è la conseguenza, non la categoria: si difende dal robot che
    # parte, non dal robot che si muove.
    if (
        capability.get("category") == "movement"
        and nome not in MOVIMENTI_SUL_POSTO
        and not _chiede_movimento(utterance)
    ):
        return None, f"nessuna intenzione di movimento in «{utterance}»"

    # Una videochiamata **apre una telecamera e un microfono verso qualcuno**
    # fuori da questa casa. È l'azione con le conseguenze meno rimediabili di
    # tutto il catalogo, e non deve poter partire da una frase male interpretata:
    # la persona chiamata dev'essere stata nominata. È la stessa guardia del
    # richiamo dei piani, applicata dove pesa di più.
    if capability.get("category") == "communication":
        try:
            chi = json.loads(funzione.get("arguments") or "{}").get("contact")
        except json.JSONDecodeError:
            chi = None
        if chi and not nomina_il_piano(utterance, chi):
            return None, f"«{utterance}» non nomina {chi}"

    return _valida_argomenti(nome, argomenti, capability, manifest)


def valida_passi_salvati(
    passi: list[dict[str, Any]],
    manifest: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """
    Rivalida un piano **scritto da una persona** contro il manifest di adesso.

    Due differenze rispetto alla validazione di una proposta del modello, ed
    entrambe hanno una ragione:

    - **niente guardia sull'intenzione di movimento.** Quella guardia esiste
      perché un modello può far partire il robot su una frase di cortesia. Qui
      l'intenzione c'è per costruzione: qualcuno ha scritto il piano e gli ha
      messo un'ora.
    - **si rivalida a ogni esecuzione, non solo al salvataggio.** Un piano
      salvato può diventare falso senza che nessuno lo tocchi: basta rinominare
      una stanza sulla mappa, cosa che su questo robot è già successa. Il
      manifest di stasera non è quello di quando il piano è stato scritto.
    """
    if manifest is None:
        return [], "manifest del dispositivo non ancora ricevuto"

    # Un piano può mescolare passi del dispositivo e passi della piattaforma —
    # «vai lì, fotografa, avvisa» — e la validazione deve conoscerli entrambi.
    # Chi poi li esegua è una conseguenza del nome, non una scelta di chi scrive.
    catalogo = list(manifest.get("capabilities", [])) + capacita.tutte()

    validi: list[dict[str, Any]] = []
    for posizione, passo in enumerate(passi, start=1):
        nome = passo.get("name")

        # I passi di controllo non li esegue nessuno: non hanno un manifest
        # contro cui essere validati, e passano intatti.
        if capacita.e_di_controllo(nome):
            validi.append(passo)
            continue

        # **Si valida quello che il dispositivo riceverà davvero.**
        #
        # `chiedi_si_o_no` esiste solo per rendere leggibile un piano: al robot
        # arriva come `ask`. Validando il nome scritto si direbbe di sì a una
        # telecamera, che di `ask` non ne ha — e il piano fallirebbe alla
        # partenza. Validando la forma riscritta, la domanda giusta viene fatta
        # al manifest giusto. Quello che si conserva resta però il passo
        # **originale**: la riscrittura si rifà al momento di consegnarlo,
        # perché il testo della domanda cambia se si sta ripetendo.
        arriva = capacita.come_arriva(passo)
        capability = next((c for c in catalogo if c["name"] == arriva["name"]), None)
        if capability is None:
            manca = (f"«{nome}», che richiede «{arriva['name']}»"
                     if arriva["name"] != nome else f"«{nome}»")
            return [], f"passo {posizione}: nessuno sa fare {manca}"

        valido, motivo = _valida_argomenti(
            arriva["name"], dict(arriva["arguments"]), capability, manifest
        )
        if valido is None:
            return [], f"passo {posizione}: {motivo}"
        validi.append(passo if arriva["name"] != nome else valido)

    return validi, None


def _valida_argomenti(
    nome: str,
    argomenti: dict[str, Any],
    capability: dict[str, Any],
    manifest: dict[str, Any],
) -> tuple[dict[str, Any] | None, str | None]:
    """Parametri obbligatori, argomenti di troppo, valori ammessi."""
    contesto = manifest.get("context", {})
    schema = _espandi_contesto(capability.get("parameters", {}), contesto)

    # I parametri mancanti si controllano **prima** dei valori ammessi: un
    # parametro assente altrimenti risulterebbe "non fra i valori ammessi",
    # che è vero ma manda a cercare nel posto sbagliato.
    for obbligatorio in schema.get("required", []):
        if obbligatorio not in argomenti:
            return None, f"manca il parametro obbligatorio {obbligatorio}"

    # Il modello aggiunge argomenti che nessuno gli ha chiesto: alla prima
    # foto vera ha passato location="cucina" a capture_image, che di parametri
    # non ne ha. È innocuo qui, ma un argomento inventato che arriva al robot
    # non lo è in generale. Si scartano invece di rifiutare il turno: la parte
    # buona della chiamata resta valida.
    ignorati = set(argomenti) - set(schema.get("properties", {}))
    for parametro in ignorati:
        argomenti.pop(parametro)

    for parametro, definizione in schema.get("properties", {}).items():
        ammessi = definizione.get("enum")
        valore = argomenti.get(parametro)
        if ammessi and valore not in ammessi:
            return None, f"{parametro}={valore!r} non è fra i valori ammessi"

    return {"name": nome, "arguments": argomenti}, None


# ── continua sotto: frasi di conferma ──────────────────────────────────────


# Cosa il robot dice quando parte. Il modello, quando chiama un tool, non
# produce testo: senza queste frasi il robot si muoverebbe in silenzio, che
# davanti a una persona anziana è la differenza fra un assistente e un
# elettrodomestico che si sposta da solo.
#
# Sono modelli fissi e non una seconda chiamata all'LLM: non serve creatività
# per dire dove si sta andando, e costerebbe un secondo in più a ogni comando.
CONFERME: dict[str, str] = {
    "goto_location": "Va bene, andiamo in {location}.",
    "goto_home": "Torno alla base.",
    "follow_me": "Ti seguo. Dimmi «fermati» quando vuoi che smetta.",
    "capture_image": "Faccio una foto.",
    "stop": "Mi fermo.",
}


def per_la_voce(testo: str | None) -> str | None:
    """
    Ripulisce il testo prima che venga pronunciato.

    Il prompt chiede al modello di non usare formattazione, ma chiedere non
    basta: alla prima prova reale il robot ha letto ad alta voce gli asterischi
    della *Divina Commedia* e un elenco puntato di nove stanze, trattini
    compresi. Le istruzioni al modello sono un'indicazione; questa funzione è
    una garanzia.
    """
    if not testo:
        return None

    ripulito = testo
    ripulito = re.sub(r"^\s{0,3}#{1,6}\s*", "", ripulito, flags=re.MULTILINE)   # titoli
    ripulito = re.sub(r"^\s*[-*•]\s+", "", ripulito, flags=re.MULTILINE)        # elenchi
    ripulito = re.sub(r"^\s*\d+[.)]\s+", "", ripulito, flags=re.MULTILINE)      # elenchi numerati
    ripulito = re.sub(r"\*{1,3}([^*]+)\*{1,3}", r"\1", ripulito)                # grassetto/corsivo
    ripulito = re.sub(r"_{1,3}([^_]+)_{1,3}", r"\1", ripulito)
    ripulito = re.sub(r"`([^`]*)`", r"\1", ripulito)                            # codice

    # Le righe diventano una frase sola: a voce, un a capo non si sente — si
    # sente solo una pausa che non c'è, o due frasi appiccicate.
    righe = [r.strip() for r in ripulito.splitlines() if r.strip()]
    unito = ""
    for riga in righe:
        if not unito:
            unito = riga
        elif unito.endswith((".", "!", "?", ":", ",", ";")):
            unito += " " + riga
        else:
            unito += ", " + riga

    return re.sub(r"\s{2,}", " ", unito).strip() or None


def frase_di_conferma(azione: dict[str, Any]) -> str | None:
    modello = CONFERME.get(azione["name"])
    if modello is None:
        return None
    try:
        return modello.format(**azione.get("arguments", {}))
    except KeyError:
        return None


def _chiede_movimento(utterance: str) -> bool:
    testo = _normalizza(utterance)
    if any(locuzione in testo for locuzione in FORME_DI_SEGUIMENTO):
        return True
    return any(re.search(rf"(^| ){re.escape(v)}( |$)", testo) for v in VERBI_DI_MOVIMENTO)


def _normalizza(testo: str) -> str:
    senza_accenti = "".join(
        c for c in unicodedata.normalize("NFD", testo.lower())
        if unicodedata.category(c) != "Mn"
    )
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", senza_accenti)).strip()


# ── trasporto verso l'LLM ──────────────────────────────────────────────────

def _chiama_llm(
    messaggi: list[dict],
    tools: list[dict],
    timeout: float = TIMEOUT_LLM,
) -> dict[str, Any]:
    corpo = json.dumps(
        {
            "model": MODELLO,
            "messages": messaggi,
            "tools": tools,
            "temperature": 0,
            "stream": False,
        }
    ).encode()

    richiesta = urllib.request.Request(
        f"{BASE_URL.rstrip('/')}/chat/completions",
        data=corpo,
        headers=_intestazioni(),
    )
    with urllib.request.urlopen(richiesta, timeout=timeout) as risposta:
        return json.loads(risposta.read())["choices"][0]["message"]


# Caricare il modello e rispondere a una frase sono due attese diverse e non
# vanno misurate con lo stesso metro: la prima può durare un minuto e non la
# aspetta nessuno, la seconda deve stare sotto gli 8 secondi del robot.
TIMEOUT_CARICAMENTO = float(os.environ.get("DOMUSMIND_LLM_LOAD_TIMEOUT", "180"))


# Ogni quanto ripassare dal modello per non farselo scaricare dalla memoria.
#
# LM Studio lo libera dopo un periodo di inattività, e la prima frase dopo la
# pausa supera il timeout del robot. È già successo: il robot ha annunciato di
# non riuscire a collegarsi mentre la piattaforma stava soltanto ricaricando.
# Tenerlo caldo da qui è più affidabile che dipendere da un'impostazione della
# finestra di LM Studio, che qualcuno prima o poi cambierà.
# **Zero lo spegne**, ed è la configurazione giusta quando il modello non è il
# nostro. La ragione per cui questo ciclo esiste — LM Studio libera la memoria
# dopo un po' di inattività — non vale per un fornitore remoto, che non ha
# niente da tenere caricato. Lì ogni colpetto è una chiamata pagata, 360 al
# giorno, anche di notte, anche quando il robot è spento.
#
# Prima non c'era modo di spegnerlo: mettere `0` non fermava il ciclo, toglieva
# la pausa — una chiamata dopo l'altra, senza respiro. Il valore che una persona
# sceglie per dire «non farlo» era il peggiore di tutti.
INTERVALLO_TEPORE_S = float(os.environ.get("DOMUSMIND_LLM_KEEPALIVE", "240"))


def mantieni_caldo() -> None:
    """Un colpetto al modello a intervalli regolari, per tenerlo in memoria."""
    if INTERVALLO_TEPORE_S <= 0:
        log.info("Modello tenuto caldo: disattivato (DOMUSMIND_LLM_KEEPALIVE=%s)",
                 INTERVALLO_TEPORE_S)
        return

    def ciclo() -> None:
        while True:
            time.sleep(INTERVALLO_TEPORE_S)
            try:
                _chiama_llm([{"role": "user", "content": "ok"}], [], timeout=TIMEOUT_CARICAMENTO)
                log.debug("modello tenuto caldo")
            except Exception as errore:
                log.warning("non sono riuscito a tenere caldo il modello: %s", errore)

    threading.Thread(target=ciclo, daemon=True).start()


def stato_modello() -> tuple[bool, str]:
    """
    Se il modello risponde, e quale. Per la pagina di amministrazione.

    Interroga l'elenco dei modelli invece di generare: è immediato e non
    disturba nulla, mentre una generazione di prova costerebbe un secondo a
    ogni ricarica della pagina.
    """
    try:
        richiesta = urllib.request.Request(
            f"{BASE_URL.rstrip('/')}/models", headers=_intestazioni()
        )
        with urllib.request.urlopen(richiesta, timeout=2) as risposta:
            disponibili = {m["id"] for m in json.loads(risposta.read()).get("data", [])}
        return MODELLO in disponibili, MODELLO
    except Exception:
        return False, MODELLO


def scalda() -> bool:
    """
    Una chiamata a vuoto all'avvio, per costringere il modello a caricarsi.

    Misurato: il primo caricamento di gpt-oss-20b richiede ~41 secondi, mentre
    il robot rinuncia dopo 8. Senza questa chiamata, la prima frase detta al
    robot dopo un periodo di inattività fallirebbe **sempre** — e sembrerebbe
    un guasto, non un caricamento.
    """
    try:
        _chiama_llm([{"role": "user", "content": "ok"}], [], timeout=TIMEOUT_CARICAMENTO)
        return True
    except Exception as errore:
        log.warning("Modello non raggiungibile su %s: %s", BASE_URL, errore)
        return False
