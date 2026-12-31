#!/usr/bin/env python3
"""
Server MCP `oroscopo`: la lettura del giorno, scritta dal modello.

**Perché non è copiato da un sito.** Era la prima idea, e sarebbe stata lo
stesso schema di `mcp_locale.py`, che legge farmaciediturno.org e funziona. Non
si fa per tre ragioni che vanno nello stesso verso: non esiste una fonte
italiana con un'API o un feed dichiarati, quindi sarebbe stato scavare dentro
l'HTML di qualcuno; leggere ad alta voce ogni mattina l'oroscopo di un
astrologo è ripubblicarlo, e questo progetto è destinato a stare in un
repository pubblico; e soprattutto un oroscopo copiato è una strada chiusa,
mentre questo è l'inizio di un'altra cosa.

**L'altra cosa**, che è il vero motivo per cui il server è fatto così: la
lettura si compone a partire da un dizionario di *ingredienti*. Oggi dentro c'è
il giorno e il segno. Domani ci possono stare il meteo, il bioritmo, cosa c'è
in calendario, quanto si è dormito — e aggiungerne uno è **una chiave nel
dizionario e una riga nel prompt**, non un rifacimento. Se questo file avesse
una funzione `oroscopo(segno)` che costruisce il testo da sola, ognuna di
quelle aggiunte sarebbe una modifica alla stessa funzione, e dopo tre sarebbe
illeggibile.

Il bioritmo in particolare è pronto a entrare appena qualcuno lo vuole: tre
sinusoidi da 23, 28 e 33 giorni contate dalla data di nascita, aritmetica pura,
nessuna fonte da interrogare. Gli manca solo una riga nel `.env`.

Il meteo invece **c'è già nel progetto**, dentro `mcp_locale.py`, e due server
MCP non si parlano fra loro: quando toccherà, la mossa è spostare la chiamata a
open-meteo dentro `mcp_comune.py`, che entrambi importano già.

Configurazione nel `.env`:

    CASA_SEGNO=leone                 # il segno di casa, quando non si dice
    OROSCOPO_TIMEOUT_S=12
    DOMUSMIND_LLM_URL=...            # gli stessi tre che usa la piattaforma
    DOMUSMIND_LLM_MODEL=...
    DOMUSMIND_LLM_KEY=...

Avvio (lo fa la piattaforma, da `platform/mcp.json`):

    python3 ../tools/mcp_oroscopo.py
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import unicodedata
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cielo  # noqa: E402
from mcp_comune import (  # noqa: E402
    AGENTE, CIELO, Cache, Server, carica_env, dove, numero, previsioni, testo,
)

carica_env()


def avviso(messaggio: str) -> None:
    """Un avviso all'avvio, **su stderr**.

    Mai su stdout, e non è una preferenza di stile: stdout *è* il canale
    JSON-RPC su cui la piattaforma parla con questo processo. Una riga di testo
    stampata lì finisce in mezzo ai messaggi del protocollo e il client la legge
    come JSON rotto — il server sembra guasto mentre funziona benissimo, e
    l'errore vero (una riga storta nel `.env`) resta invisibile sotto quello
    finto. La piattaforma raccoglie lo stderr dei figli, quindi questi avvisi
    si rileggono nei suoi log.
    """
    print(f"[oroscopo] {messaggio}", file=sys.stderr, flush=True)

#: I dodici segni **con il loro articolo**, perché «per il vergine» si sente
#: subito ed è il genere di sbavatura che fa sembrare finto tutto il resto. Due
#: sono plurali e due vogliono l'elisione: una tabella è più corta di qualunque
#: regola si possa scrivere per ricavarli.
SEGNI = {
    "ariete": "l'",
    "toro": "il ",
    "gemelli": "i ",
    "cancro": "il ",
    "leone": "il ",
    "vergine": "la ",
    "bilancia": "la ",
    "scorpione": "lo ",
    "sagittario": "il ",
    "capricorno": "il ",
    "acquario": "l'",
    "pesci": "i ",
}

#: I nomi italiani del giorno e del mese, scritti qui invece di chiesti a
#: `strftime`. Il formato `%A %B` dipende dalla *locale* del processo, e quella
#: di un servizio di sistema è quasi sempre `C`: il modello si vedeva arrivare
#: «Sunday 27 December», e in una prova ha risposto parlando del weekend
#: sbagliato. Una dipendenza da una variabile d'ambiente che nessuno imposta
#: apposta è un guasto che aspetta la macchina giusta.
GIORNI = ("lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica")
MESI = ("gennaio", "febbraio", "marzo", "aprile", "maggio", "giugno", "luglio",
        "agosto", "settembre", "ottobre", "novembre", "dicembre")


def in_italiano(giorno: date) -> str:
    return f"{GIORNI[giorno.weekday()]} {giorno.day} {MESI[giorno.month - 1]} {giorno.year}"

# ── chi abita qui ──────────────────────────────────────────────────────────
#
# **I dati di nascita non escono di casa.** Da `NASCITA` si calcolano qui, sul
# posto, il segno solare, l'ascendente e il bioritmo; al modello arrivano solo
# le parole che ne derivano — «capricorno», «ascendente leone», «fisico al
# minimo». La data, l'ora e il luogo restano nel `.env`. Non è una precauzione
# simbolica: sono i tre dati con cui si apre un conto corrente, e non c'è
# nessuna ragione per cui debbano attraversare la rete per far scrivere tre
# frasi sul mattino.

def _carica_nascita() -> dict[str, object] | None:
    """La riga di nascita dal `.env`, o niente se non c'è o è scritta male."""
    grezzo = testo("NASCITA")
    if not grezzo:
        return None
    try:
        quando = datetime.fromisoformat(grezzo)
    except ValueError:
        return None
    return {
        "quando": quando,
        "fuso": testo("NASCITA_FUSO", "Europe/Rome"),
        "lat": numero("NASCITA_LAT", 0.0),
        "lon": numero("NASCITA_LON", 0.0),
        "incertezza": numero("NASCITA_INCERTEZZA_MIN", 0),
    }


NASCITA = _carica_nascita()


def _segno_di_casa() -> str:
    """
    Il segno di chi abita qui: **calcolato**, se si sa quando è nato.

    Prima era una stringa da scrivere a mano nel `.env`, e andava bene finché
    il segno era l'unica cosa che serviva. Con la data di nascita non serve
    più scriverlo: il segno solare *è* dove stava il Sole quel giorno, e
    calcolarlo evita anche l'errore classico delle tabelle di date, che
    sbagliano di un giorno su chi è nato a cavallo di due segni — il Sole non
    cambia segno alla stessa ora ogni anno.

    `CASA_SEGNO` resta come ripiego per chi non vuole dare la data di nascita.
    """
    if NASCITA:
        jd = cielo.giorno_giuliano(
            cielo.in_universale(NASCITA["quando"], NASCITA["fuso"])
        )
        return cielo.segno_di(cielo.longitudine_solare(jd))
    return testo("CASA_SEGNO").strip().lower()


CASA = _segno_di_casa()

#: Più lungo dei sei secondi di `mcp_comune`: qui dall'altra parte c'è un
#: modello che genera, non un sito che risponde. Il prezzo lo paga **una volta
#: al giorno per segno**, e per quello di casa normalmente nemmeno quella —
#: vedi lo scaldamento qui sotto.
TIMEOUT_S = numero("OROSCOPO_TIMEOUT_S", 25)

#: Due giorni: la chiave contiene già la data, quindi la scadenza serve solo a
#: non tenere per sempre roba vecchia. Trenta voci di cache bastano per i dodici
#: segni di oggi e di domani.
cache = Cache("oroscopo", 48 * 3600)

server = Server("oroscopo")


# ── il segno ───────────────────────────────────────────────────────────────

def _riconosci(segno: str | None) -> str | None:
    """
    Il segno come lo dice la gente, ridotto a uno dei dodici.

    Tollera accenti, maiuscole e l'articolo davanti, perché «dimmi l'oroscopo
    della Vergine» è il modo normale di chiederlo e un modello piccolo passa
    avanti la frase più o meno com'è.
    """
    if not segno:
        return None
    pulito = unicodedata.normalize("NFD", str(segno).strip().lower())
    pulito = "".join(c for c in pulito if unicodedata.category(c) != "Mn")
    for nome in SEGNI:
        if nome in pulito:
            return nome
    return None


# ── le persone ─────────────────────────────────────────────────────────────

class Persona(NamedTuple):
    """Una persona di cui si sa nascita, ora e luogo."""
    nome: str
    quando: datetime
    fuso: str
    lat: float
    lon: float
    incertezza: float

    def carta(self) -> tuple[float, float]:
        """Longitudine del Sole e dell'ascendente alla nascita."""
        jd = cielo.giorno_giuliano(cielo.in_universale(self.quando, self.fuso))
        return cielo.longitudine_solare(jd), cielo.ascendente(jd, self.lat, self.lon)


#: Come si chiama chi abita qui. Serve perché la lettura a due deve poterlo
#: **nominare**: «Roberto, non accelerare» si capisce, «la prima persona, non
#: accelerare» no. Senza nome dichiarato resta un generico che funziona lo
#: stesso in italiano parlato.
CASA_NOME = testo("CASA_NOME", "tu").strip() or "tu"

#: Prefisso delle altre persone nel `.env`. Una riga per persona:
#:
#:     PERSONA_GIULIA=1990-05-14T09:20|Europe/Rome|45.4642|9.1900|15
#:
#: I campi sono gli stessi di `NASCITA*`, separati da barre verticali:
#: quando, fuso, latitudine, longitudine est, incertezza sull'ora in minuti
#: (l'ultimo si può omettere). La barra invece della virgola perché le
#: coordinate in italiano si scrivono spesso con la virgola decimale, e la
#: prima persona che prova `45,9411` non deve ritrovarsi la riga spezzata in
#: due campi. JSON dentro una variabile d'ambiente sarebbe stato peggio: le
#: virgolette dentro un `.env` si perdono con una facilità impressionante.
PREFISSO_PERSONA = "PERSONA_"


def _leggi_persona(nome: str, riga: str) -> Persona | None:
    """Una riga `PERSONA_*`, o niente se è scritta male.

    Non solleva: una riga storta nel `.env` deve far mancare **quella**
    persona, non impedire al server di partire. Lo stesso criterio di
    `_carica_nascita`.
    """
    campi = [c.strip() for c in riga.split("|")]
    if len(campi) < 4:
        avviso(f"PERSONA_{nome.upper()}: servono almeno quando|fuso|lat|lon")
        return None
    try:
        quando = datetime.fromisoformat(campi[0])
        lat, lon = float(campi[2].replace(",", ".")), float(campi[3].replace(",", "."))
        incertezza = float(campi[4].replace(",", ".")) if len(campi) > 4 and campi[4] else 0.0
    except ValueError as errore:
        avviso(f"PERSONA_{nome.upper()}: non si legge ({errore})")
        return None
    return Persona(nome.lower(), quando, campi[1] or "Europe/Rome", lat, lon, incertezza)


def _carica_persone() -> dict[str, Persona]:
    """Tutte le persone note: quella di casa più le `PERSONA_*` del `.env`.

    Chi abita qui entra con il suo nome **e** con gli alias «io» e «me», perché
    la domanda vera è «come va oggi fra me e Giulia» e nessuno dice il
    proprio nome parlando di sé.
    """
    persone: dict[str, Persona] = {}
    if NASCITA:
        casa = Persona(
            CASA_NOME.lower(), NASCITA["quando"], str(NASCITA["fuso"]),
            float(NASCITA["lat"]), float(NASCITA["lon"]), float(NASCITA["incertezza"]),
        )
        for alias in (casa.nome, "io", "me"):
            persone[alias] = casa
    for chiave, valore in os.environ.items():
        if chiave.startswith(PREFISSO_PERSONA) and valore.strip():
            nome = chiave[len(PREFISSO_PERSONA):].strip().lower()
            if (persona := _leggi_persona(nome, valore)):
                persone[nome] = persona
    return persone


PERSONE = _carica_persone()


def _chi(nome: str | None) -> Persona | None:
    """La persona chiamata così, tollerando accenti, maiuscole e preposizioni.

    «fra me e la Giulia» deve funzionare: a voce la gente mette l'articolo
    davanti ai nomi, e il modello passa avanti la frase più o meno com'è.
    """
    if not nome:
        return None
    pulito = unicodedata.normalize("NFD", str(nome).strip().lower())
    pulito = "".join(c for c in pulito if unicodedata.category(c) != "Mn")
    if (esatto := PERSONE.get(pulito)):
        return esatto
    for chiave, persona in PERSONE.items():
        if re.search(rf"\b{re.escape(chiave)}\b", pulito):
            return persona
    return None


# ── dagli angoli alle cose della giornata ──────────────────────────────────

#: Cosa riguarda ciascuna coppia di punti, detto in cose della vita.
#:
#: Questa tabella e la prossima sono il pezzo che mancava, e la mancanza si
#: sentiva: la prima lettura a due diceva «quando ciò che uno porta dentro
#: incontra come l'altro appare fuori» — una frase che letta a colazione non
#: vuol dire niente. Era colpa mia, non del modello: gli passavo la
#: **geometria** («quadratura fra il Sole di lei e il tuo ascendente») e gli
#: vietavo di nominarla, così gli restava solo la perifrasi.
#:
#: Il principio, che vale per tutto il server: **il dizionario degli
#: ingredienti porta il significato, non la misura.** Lo faceva già
#: `cielo.in_parole`, che passa «al minimo» e non «−0,94» — ed è per quello che
#: la lettura singola funzionava mentre questa no. Qui mancava la stessa
#: funzione, un gradino più in là.
#:
#: Tradurre qui invece che lasciar fare al modello ha avuto anche un effetto
#: che non mi aspettavo: la lettura è passata da **25 secondi a 5,5**. Il
#: modello non deve più inventarsi il ponte fra i gradi e la vita, e smette di
#: ragionare a vuoto. Un prompt più chiaro non è solo più chiaro: è più
#: economico.
DI_COSA_PARLA = {
    "soli": "cosa conta per loro due, e cosa mettono davanti a tutto",
    "ascendenti": "il passo con cui partono e il modo in cui si presentano",
    "sole-ascendente": "quello che uno vuole davvero, contro il modo in cui l'altro si muove",
}

#: Come va, per ciascun aspetto, detto in cose che si fanno.
#:
#: Niente «armonia» e «tensione»: sono parole da rivista, e un modello che le
#: legge le ricopia. Qui c'è cosa succede in una giornata.
COME_VA = {
    "congiunzione": "spingono nella stessa direzione, e si caricano a vicenda: va bene finché non esagerano",
    "sestile":      "si incastrano senza fatica, basta che uno dei due cominci",
    "quadratura":   "si pestano i piedi: non è che vogliano cose diverse, è che le vogliono in due tempi diversi",
    "trigono":      "va liscio da sé, senza che debbano provarci",
    "opposizione":  "tirano da parti opposte, e ognuno vede quello che all'altro sfugge",
}


def fra_due_carte(a: Persona, b: Persona) -> dict[str, str]:
    """Gli angoli fra due carte, già tradotti in cose della giornata.

    Le coppie senza aspetto **non entrano**, e non è una semplificazione: due
    punti qualsiasi, il più delle volte, non formano nessun angolo notevole.
    Dire qualcosa lo stesso — prendendo l'aspetto più vicino per quanto lontano
    sia — è il modo preciso in cui un oroscopo diventa vero per chiunque, che è
    l'unica cosa che questo progetto cerca di non fare.
    """
    (sole_a, asc_a), (sole_b, asc_b) = a.carta(), b.carta()
    coppie = (
        ("soli", sole_a, sole_b, None),
        ("ascendenti", asc_a, asc_b, None),
        ("sole-ascendente", sole_a, asc_b, (a.nome, b.nome)),
        ("sole-ascendente", sole_b, asc_a, (b.nome, a.nome)),
    )
    voci: dict[str, str] = {}
    for genere, x, y, chi in coppie:
        _, nome, _ = cielo.aspetto(x, y)
        if not nome:
            continue
        tema = DI_COSA_PARLA[genere]
        if chi:
            tema = f"quello che vuole {chi[0]}, contro il modo in cui si muove {chi[1]}"
        # Niente preposizione davanti: «su il passo con cui partono» è quello
        # che viene fuori mettendo «su» davanti a un tema qualunque, e in
        # italiano la preposizione andrebbe articolata secondo l'iniziale del
        # tema. Queste etichette **le legge il modello**, e un modello che
        # riceve italiano sgrammaticato ne restituisce.
        etichetta = tema
        # Due coppie possono cadere sullo stesso tema: la chiave deve restare
        # unica o la seconda cancella la prima, e il modello riceverebbe metà
        # di quello che ha calcolato.
        while etichetta in voci:
            etichetta += " "
        voci[etichetta] = COME_VA[nome]
    return voci


# ── gli ingredienti ────────────────────────────────────────────────────────

def ingredienti(segno: str, giorno: date) -> dict[str, str]:
    """
    Tutto quello che entra nella lettura di quel giorno per quel segno.

    **È il punto di estensione del server**, ed è l'unica funzione che va
    toccata per far entrare qualcosa di nuovo: un meteo, un bioritmo, quanti
    appuntamenti ci sono in calendario. Chi aggiunge una voce qui la trova
    automaticamente nel prompt, perché `_prompt` le scorre tutte invece di
    nominarle una per una.

    Le chiavi sono in italiano perché finiscono **lette dal modello**: sono
    parte del testo, non nomi di variabili.

    Di queste voci, **una sola è una parola e tutte le altre sono conti**: il
    segno, l'ascendente, la Luna e i tre cicli escono da `cielo.py`, che non
    interroga niente e dà gli stessi numeri a chiunque li rifaccia. Resta
    inventato il salto da lì alla frase — quello è inventato in qualunque
    oroscopo sia mai stato scritto — ma parte da qualcosa invece che dal nulla,
    e due persone nate in giorni diversi ottengono davvero letture diverse,
    non la stessa con un nome di segno sostituito.

    Gli elementi personali si aggiungono **solo per il segno di casa**: se
    qualcuno chiede l'oroscopo della vergine, l'ascendente e il bioritmo di chi
    abita qui non c'entrano niente, e infilarli lì dentro produrrebbe una
    lettura che parla di una persona mentre dice di parlare di un'altra.
    """
    voci = {
        "segno": segno,
        "giorno": in_italiano(giorno),
    }

    jd = cielo.giorno_giuliano(datetime(giorno.year, giorno.month, giorno.day, 12))
    fase, quota = cielo.fase_lunare(jd)
    voci["luna"] = f"{fase}, illuminata al {cielo.illuminazione(quota) * 100:.0f} per cento"

    # La chiave dice **previsione**, non «tempo». Non è pignoleria: il modello
    # legge questa parola, e con «tempo: pioggia debole» ha scritto «sotto la
    # pioggia fine» mentre fuori era soltanto nuvoloso. Quella riga è la sintesi
    # attesa di una giornata intera, con una probabilità accanto — non è un
    # fatto del presente, e il nome della chiave è il primo posto in cui dirlo.
    if (previsione := _che_tempo_fa(giorno)):
        voci["previsione per la giornata"] = previsione

    if NASCITA and segno == CASA:
        ascendente, dubbio = cielo.ascendente_incerto(
            NASCITA["quando"], NASCITA["fuso"],
            NASCITA["lat"], NASCITA["lon"], NASCITA["incertezza"],
        )
        voci["ascendente"] = ascendente + (f" ({dubbio})" if dubbio else "")

        cicli = cielo.bioritmo(NASCITA["quando"].date(), giorno)
        voci["bioritmo"] = ", ".join(
            f"{nome} {cielo.in_parole(valore)}" for nome, valore in cicli.items()
        )

    return voci


#: Il comune di casa, lo stesso che usano farmacie e meteo.
CASA_COMUNE = testo("CASA_COMUNE") or testo("FARMACIE_INDIRIZZO")


def _che_tempo_fa(giorno: date) -> str | None:
    """
    Il tempo previsto a casa, in poche parole, o niente.

    **Fallisce in silenzio di proposito**, al contrario dello strumento `meteo`
    di `mcp_locale.py` che a un guasto risponde dicendolo. Lì il tempo è la
    risposta, e tacere vorrebbe dire mentire; qui è un ingrediente fra sei, e
    un oroscopo senza la riga del meteo è semplicemente un oroscopo un po' più
    generico. Rinunciare a una lettura del mattino perché open-meteo non
    risponde sarebbe sproporzionato.

    Solo oggi e domani: più in là open-meteo lo darebbe, ma una lettura del
    giorno non si chiede mai per la settimana prossima.
    """
    scarto = (giorno - date.today()).days
    if not CASA_COMUNE or scarto not in (0, 1):
        return None
    try:
        posto = dove(CASA_COMUNE)
        if posto is None:
            return None
        dati = previsioni(posto[0], posto[1])
        g = dati["daily"]
        parole = (
            f"{CIELO.get(g['weather_code'][scarto], 'tempo incerto')}, "
            f"da {round(g['temperature_2m_min'][scarto])} a "
            f"{round(g['temperature_2m_max'][scarto])} gradi"
        )
        pioggia = g["precipitation_probability_max"][scarto]
        if pioggia is not None and pioggia >= 20:
            parole += f", {pioggia} per cento di probabilità di pioggia"
        return parole
    except Exception:                                            # noqa: BLE001
        return None


def _prompt(voci: dict[str, str]) -> str:
    descrizione = "\n".join(f"- {chiave}: {valore}" for chiave, valore in voci.items())
    return (
        "Scrivi la lettura del giorno per questo segno zodiacale.\n\n"
        f"{descrizione}\n\n"
        "Regole:\n"
        "- due o tre frasi, non di più: viene letta ad alta voce da un robot "
        "di casa a colazione;\n"
        "- italiano semplice e asciutto, niente parole da rivista;\n"
        "- niente previsioni su salute, soldi o morte, e niente consigli "
        "medici: è un passatempo del mattino;\n"
        "- **intreccia gli elementi elencati sopra**, non elencarli: se la "
        "luna è calante o un ciclo è al minimo, dev'essere il tono della frase, "
        "non una cosa che viene nominata. Non scrivere mai le parole "
        "«bioritmo», «ciclo fisico», «ascendente» né percentuali;\n"
        "- quando c'è l'ascendente, è una sfumatura del carattere accanto al "
        "segno, non un secondo oroscopo;\n"
        "- **il tempo è una previsione, non un fatto**: se c'è una probabilità "
        "di pioggia, parlane come di qualcosa che può arrivare («una giornata "
        "che si annuncia…», «se poi piove…»), mai come di qualcosa che sta "
        "già succedendo. Chi ascolta è alla finestra e vede com'è davvero;\n"
        "- non cominciare con «Oroscopo» né ripetere il nome del segno "
        "all'inizio: chi ascolta sa già cosa ha chiesto.\n\n"
        "Scrivi solo la lettura, senza titolo e senza virgolette."
    )


# ── il modello ─────────────────────────────────────────────────────────────

def _chiedi_al_modello(prompt: str, timeout: float | None = None) -> str:
    url = testo("DOMUSMIND_LLM_URL", "http://127.0.0.1:1234/v1").rstrip("/")
    chiave = testo("DOMUSMIND_LLM_KEY")

    #: Qui si può usare il modello grosso, e conviene. Ovunque altro nella
    #: piattaforma la scelta è vincolata dalla fretta — il robot si dà otto
    #: secondi per un turno intero — ma questa lettura si scrive **una volta al
    #: giorno per segno** e poi sta in cache, e per quello di casa la scrive il
    #: filo di scaldamento mentre nessuno aspetta. È l'unico punto del sistema
    #: dove la latenza non costa niente, e con `fast` si vede: tre frasi al
    #: giorno sono il posto sbagliato dove risparmiare.
    modello = testo("OROSCOPO_MODELLO") or testo("DOMUSMIND_LLM_MODEL", "openai/gpt-oss-20b")

    corpo = json.dumps({
        "model": modello,
        "messages": [{"role": "user", "content": prompt}],
        # Non zero, al contrario di quasi tutto il resto della piattaforma: qui
        # si vuole che due giorni uguali diano letture diverse. La stabilità
        # *dentro* la giornata non viene dalla temperatura, viene dalla cache —
        # che è il posto giusto, perché è una decisione sul tempo e non sul
        # modo di generare.
        "temperature": 0.9,
        # Molto largo, e non perché la lettura sia lunga: tre frasi stanno in
        # sessanta token. Questi modelli **ragionano prima di rispondere**, in
        # un campo `reasoning` a parte che però pesca dallo stesso budget, e il
        # ragionamento costa venti volte il risultato.
        #
        # Misurato sul gateway, con `top`, a parità di prompt:
        #
        #     tetto   ragionamento   scritto
        #      220        —          tagliato a metà frase
        #      700       699         niente: risposta vuota
        #     2000      1999         niente: risposta vuota
        #     4000      1213         la lettura, in 7,7 secondi
        #
        # La riga da guardare è la terza: con il tetto a 2000 il modello ne
        # consuma 1999 **e viene troncato mentre ancora pensa**, quindi non
        # arriva mai a scrivere. Dare più spazio non lo fa ragionare di più: a
        # 4000 gliene bastano 1213, perché può fermarsi quando ha finito invece
        # di essere tagliato. Un tetto stretto non accorcia il ragionamento, lo
        # interrompe — ed è il motivo per cui questo numero non va limato.
        #
        # Il sintomo è insidioso perché non somiglia a un tetto basso: somiglia
        # a un modello rotto, e ha fatto fallire la prima lettura a due voci.
        # Il tetto serve solo a fermare una generazione impazzita; la misura
        # del testo la dà il prompt.
        "max_tokens": 4000,
        "stream": False,
    }).encode()

    richiesta = urllib.request.Request(
        f"{url}/chat/completions",
        data=corpo,
        headers={
            "Content-Type": "application/json",
            "User-Agent": AGENTE,
            **({"Authorization": f"Bearer {chiave}"} if chiave else {}),
        },
    )
    # Il `timeout` esplicito serve **solo al filo di scaldamento**. Dal vivo
    # vale TIMEOUT_S, che è tenuto sotto i 30 secondi con cui la piattaforma
    # taglia una chiamata MCP: aspettare più del proprio padrone non serve a
    # niente, si resta appesi a una risposta che nessuno leggerà più.
    with urllib.request.urlopen(richiesta, timeout=timeout or TIMEOUT_S) as risposta:
        dati = json.loads(risposta.read())
    scelta = dati["choices"][0]
    scritto = (scelta["message"].get("content") or "").strip()

    # Se il modello è stato interrotto a metà, si taglia all'ultima frase
    # finita. Una lettura più corta non la nota nessuno; una che si interrompe
    # a metà parola la nota chiunque, e letta da un sintetizzatore vocale
    # sembra che il robot si sia rotto.
    if scelta.get("finish_reason") == "length":
        scritto = _fino_all_ultima_frase(scritto)
    return scritto


def _fino_all_ultima_frase(scritto: str) -> str:
    fine = max(scritto.rfind("."), scritto.rfind("!"), scritto.rfind("?"))
    return scritto[: fine + 1].strip() if fine > 0 else ""


def lettura(segno: str, giorno: date, timeout: float | None = None) -> str:
    """La lettura di quel segno per quel giorno, dalla cache o appena scritta.

    `timeout` serve **solo al filo di scaldamento**: lì nessuno aspetta, e
    stringere come per una chiamata dal vivo è il modo di non riempire la
    cache proprio nei giorni in cui il modello è lento — cioè nei giorni in cui
    la cache servirebbe di più. Misurato sul campo: la stessa lettura che a
    mezzogiorno costava 8 secondi la sera ne ha chiesti 55, e con il timeout
    stretto lo scaldamento falliva in silenzio lasciando pagare il conto alla
    prima domanda della giornata, che è quella a colazione.
    """
    chiave = f"{giorno.isoformat()}:{segno}"
    gia_scritta = cache.leggi(chiave)
    if gia_scritta:
        return gia_scritta

    testo_nuovo = _chiedi_al_modello(_prompt(ingredienti(segno, giorno)), timeout=timeout)
    if not testo_nuovo:
        # Si restituisce il vuoto invece di sollevare: chi chiama sa dirlo
        # meglio di un messaggio d'errore generico, e soprattutto **non si
        # mette in cache**, se no il buco di oggi durerebbe fino a domani.
        return ""
    # Qualche modello incornicia comunque: le virgolette lette ad alta voce
    # non si sentono, ma nel registro confondono chi cerca di capire cosa è
    # stato detto davvero.
    testo_nuovo = testo_nuovo.strip().strip('"').strip()
    cache.scrivi(chiave, testo_nuovo)
    return testo_nuovo


# ── la giornata a due ──────────────────────────────────────────────────────

def ingredienti_insieme(a: Persona, b: Persona, giorno: date) -> dict[str, str]:
    """Cosa entra nella lettura di due persone che passano insieme la giornata.

    Tre famiglie di ingredienti, e vale la pena distinguerle perché hanno
    affidabilità diverse:

    * **quello che condividono** — il tempo e la Luna sono gli stessi per tutti
      e due, e sono misure;
    * **come stanno oggi, ciascuno** — i cicli, che sono conti esatti su una
      convenzione arbitraria;
    * **come si parlano le due carte** — gli angoli, che sono conti esatti su
      una convenzione *interpretata*, tradotta da `DI_COSA_PARLA` e `COME_VA`.

    Le voci escono già in lingua parlata, e i nomi delle persone ci sono
    dentro: la lettura deve poter dire «Roberto, non accelerare», che è una
    cosa che si capisce, invece di «la prima persona», che non lo è.
    """
    voci: dict[str, str] = {}

    if (previsione := _che_tempo_fa(giorno)):
        voci["previsione per la giornata"] = previsione

    jd = cielo.giorno_giuliano(datetime(giorno.year, giorno.month, giorno.day, 12))
    fase, _ = cielo.fase_lunare(jd)
    voci["luna"] = fase

    cicli = {p.nome: cielo.bioritmo(p.quando.date(), giorno) for p in (a, b)}
    for nome, c in cicli.items():
        voci[f"come sta oggi {nome}"] = ", ".join(
            f"{ciclo} {cielo.in_parole(valore)}" for ciclo, valore in c.items()
        )

    # Dove i due cicli omonimi hanno lo stesso segno, la giornata li tratta
    # allo stesso modo: è la cosa più concreta che esca da tutto il calcolo, e
    # merita una voce sua invece di restare da dedurre fra due righe.
    insieme = [
        ciclo for ciclo in cielo.CICLI
        if (cicli[a.nome][ciclo] > 0) == (cicli[b.nome][ciclo] > 0)
    ]
    if insieme:
        voci["in cui si somigliano oggi"] = ", ".join(insieme)

    voci.update(fra_due_carte(a, b))
    return voci


def _prompt_insieme(a: Persona, b: Persona, voci: dict[str, str]) -> str:
    descrizione = "\n".join(f"- {chiave}: {valore}" for chiave, valore in voci.items())
    return (
        f"Scrivi come si annuncia oggi la giornata per {a.nome} e {b.nome}, "
        "che la passano insieme.\n\n"
        f"{descrizione}\n\n"
        "Regole:\n"
        "- **tre frasi**, non di più. Viene letta ad alta voce a colazione, e "
        "chi ascolta deve capire al primo ascolto, senza poter rileggere;\n"
        "- parole concrete e cose che si fanno. **Vietate le frasi astratte** "
        "tipo «il modo di stare al mondo», «ciò che porti dentro», «l'energia "
        "che vi attraversa»: se una frase non si può disegnare, riscrivila;\n"
        f"- chiamali per nome, {a.nome} e {b.nome}. Mai «uno» e «l'altro»;\n"
        "- di' **una cosa pratica** che possono fare o evitare oggi;\n"
        "- parla della giornata, non del loro rapporto: nessun giudizio su di "
        "loro, niente previsioni su salute, soldi o morte. È un passatempo "
        "del mattino;\n"
        "- non nominare astrologia, bioritmi, segni, ascendenti, gradi, "
        "percentuali né la data;\n"
        "- **il tempo è una previsione, non un fatto**: chi ascolta è alla "
        "finestra e vede com'è davvero.\n\n"
        "Scrivi solo le tre frasi, senza titolo e senza virgolette."
    )


def lettura_insieme(
    a: Persona, b: Persona, giorno: date, timeout: float | None = None
) -> str:
    """La lettura a due, dalla cache o appena scritta.

    La chiave mette i due nomi **in ordine alfabetico**: «fra me e Giulia»
    e «fra Giulia e me» sono la stessa domanda, e sarebbe sciocco pagare
    due generazioni e tenere due risposte diverse per la stessa giornata.

    L'ordine nel *prompt* invece resta quello chiesto, perché la prima frase
    tende a parlare del primo nominato e chi chiede si aspetta di sentirsi
    nominare per primo.
    """
    chiave = f"{giorno.isoformat()}:insieme:" + ":".join(sorted((a.nome, b.nome)))
    if (gia_scritta := cache.leggi(chiave)):
        return gia_scritta

    scritta = _chiedi_al_modello(
        _prompt_insieme(a, b, ingredienti_insieme(a, b, giorno)), timeout=timeout
    )
    if not scritta:
        return ""
    scritta = scritta.strip().strip('"').strip()
    cache.scrivi(chiave, scritta)
    return scritta


# ── lo strumento ───────────────────────────────────────────────────────────

SENZA_SEGNO = (
    "Non so di che segno sei: manca `CASA_SEGNO` nel file .env del progetto. "
    "Dillo a chi te lo ha chiesto, oppure fatti dire il segno e richiedimelo."
)


@server.strumento(
    "oroscopo",
    "La lettura del giorno per un segno zodiacale: come andrà la giornata. "
    "Usalo quando qualcuno chiede l'oroscopo, come sarà la giornata secondo "
    "le stelle, o cosa dicono gli astri. Se non dice di che segno, lascia "
    "vuoto il parametro: c'è un segno predefinito per questa casa.",
    {
        "segno": {
            "type": "string",
            "enum": list(SEGNI),
            "description": "Il segno zodiacale, se la persona lo ha detto",
        },
        "quando": {
            "type": "string",
            "enum": ["oggi", "domani"],
            "description": "Per quale giorno. Senza indicazioni, oggi",
        },
    },
)
def oroscopo(segno: str | None = None, quando: str = "oggi") -> str:
    # **Il segno di casa non è una rete di sicurezza**: vale quando non è stato
    # detto niente, non quando è stato detto qualcosa che non si capisce. La
    # prima versione faceva `_riconosci(segno) or _riconosci(CASA)`, e a
    # «scorpioni rossi» rispondeva con l'oroscopo del leone senza dire niente —
    # cioè la risposta plausibile e sbagliata, il guasto esatto che questo
    # progetto passa il tempo a togliere di mezzo. Meglio ammettere di non aver
    # capito: chi ha chiesto ripete, e ci mette due secondi.
    if segno:
        scelto = _riconosci(segno)
        if scelto is None:
            return (
                f"«{segno}» non è uno dei dodici segni. "
                f"Sono: {', '.join(SEGNI)}."
            )
    else:
        scelto = _riconosci(CASA)
        if scelto is None:
            return SENZA_SEGNO

    giorno = date.today() + (timedelta(days=1) if quando == "domani" else timedelta())
    scritta = lettura(scelto, giorno)
    if not scritta:
        return (
            "Non mi è riuscita la lettura di oggi. "
            "Dillo a chi te lo ha chiesto e riprova fra poco."
        )
    quando_si_dice = "Domani" if quando == "domani" else "Oggi"
    return f"{quando_si_dice}, per {SEGNI[scelto]}{scelto}: {scritta}"


#: La lettura a due è **spenta** se non si accende esplicitamente, e la
#: ragione non è la prudenza generica: va a modello con un prompt che gli
#: costa molto più di quello a una voce, e la cosa non è ancora capita. Lo
#: stesso tipo di richiesta è stata misurata a 5,5 secondi e a oltre 120, con
#: lo stesso gateway e a pochi minuti di distanza, mentre un prompt banale su
#: quel modello costa 8 secondi — quindi è il prompt, non la rete, ma quale
#: parte del prompt resta da scoprire.
#:
#: Spenta, questa funzione non costa niente a nessuno: lo strumento non viene
#: registrato, quindi non occupa un posto nell'elenco davanti al modello, e lo
#: scaldamento non la tocca. Il calcolo sotto — `cielo.aspetto`,
#: `fra_due_carte`, le persone del `.env` — resta buono e collaudato: è quello
#: che serve a chi la riprenderà in mano.
#:
#:     OROSCOPO_INSIEME=1
INSIEME_ATTIVA = testo("OROSCOPO_INSIEME").strip().lower() in ("1", "si", "sì", "true", "vero")


def giornata_insieme(chi: str, con: str) -> str:
    # Stessa regola del segno: chi non si riconosce si dice, non si indovina.
    # Qui conta ancora di più, perché sbagliare persona vuol dire mandare in
    # giro la data di nascita di qualcuno dentro la lettura di qualcun altro.
    noti = sorted({p.nome for p in PERSONE.values()})
    if not noti:
        return (
            "Non conosco nessuno: manca la data di nascita nel file .env. "
            "Dillo a chi te lo ha chiesto."
        )
    primo, secondo = _chi(chi), _chi(con)
    mancanti = [
        detto for detto, trovato in ((chi, primo), (con, secondo)) if trovato is None
    ]
    if mancanti:
        return (
            f"Non so chi sia {' né '.join(f'«{m}»' for m in mancanti)}. "
            f"Conosco: {', '.join(noti)}."
        )
    if primo.nome == secondo.nome:
        return (
            f"{primo.nome.capitalize()} e {secondo.nome.capitalize()} sono la "
            "stessa persona: per una sola chiedimi l'oroscopo."
        )

    scritta = lettura_insieme(primo, secondo, date.today())
    if not scritta:
        return (
            "Non mi è riuscita la lettura di oggi. "
            "Dillo a chi te lo ha chiesto e riprova fra poco."
        )
    return f"Oggi, per {primo.nome} e {secondo.nome}: {scritta}"


# La registrazione è **fuori** dal decoratore proprio perché è condizionata:
# uno strumento non registrato non compare nell'elenco che la piattaforma mette
# davanti al modello, e quindi non c'è. Scritto come decoratore con un `if`
# dentro, lo strumento ci sarebbe comunque e risponderebbe «sono spento»,
# occupando un posto nell'elenco per dire di no.
if INSIEME_ATTIVA:
    server.strumento(
        "giornata_insieme",
        "Come si annuncia oggi la giornata per DUE persone che la passano "
        "insieme. Usalo quando qualcuno chiede come va oggi fra lui e un'altra "
        "persona, o fra due persone di casa — per esempio «come va oggi fra me "
        "e Giulia». Per sé si può dire «io».",
        {
            "chi": {
                "type": "string",
                "description": "La prima persona. «io» per chi sta parlando",
            },
            "con": {
                "type": "string",
                "description": "L'altra persona, con il suo nome",
            },
        },
        richiesti=["chi", "con"],
    )(giornata_insieme)


# ── lo scaldamento ─────────────────────────────────────────────────────────

def _scalda() -> None:
    """
    Scrive in anticipo la lettura di casa, in un filo a parte, **ogni giorno**.

    Senza, la **prima** domanda della giornata paga la generazione: qualche
    secondo, dentro i trenta di timeout di un tool MCP ma pericolosamente
    vicino agli otto che il robot si dà per un turno intero. E la prima
    domanda della giornata è esattamente quella che si fa a colazione, cioè
    il caso d'uso.

    Fallisce in silenzio di proposito: è un'ottimizzazione, e un server che non
    parte perché non è riuscito a scaldarsi sarebbe peggio del problema che
    risolve. Se va male, la prima domanda paga e basta.

    **Perché si ripete, invece di scaldare una volta e basta.** La prima
    versione girava solo all'avvio, e sembrava giusta finché la piattaforma
    veniva riavviata di continuo — cioè durante lo sviluppo. In esercizio la
    piattaforma resta su per giorni: il 29 dicembre 2026 la cache conteneva
    ancora la lettura del 28, e la prima domanda del mattino è andata in
    timeout dopo 26 secondi. Misurata dopo: generare costa **41 secondi**,
    contro i 25 del tetto di questo strumento e i 30 oltre i quali la
    piattaforma taglia qualunque chiamata MCP. Senza cache calda **non ce la
    può fare**, e alzare i timeout non servirebbe: il tetto vero è quello
    della piattaforma.

    Il filo dorme fino a poco dopo la mezzanotte e riscalda il giorno nuovo.
    Dorme a tratti e ricontrolla la data invece di fidarsi di una dormita
    lunga: una macchina che si sospende o un orologio che si risincronizza
    rendono bugiardo qualunque conto fatto in anticipo.
    """
    oggi = date.today()
    try:
        if _riconosci(CASA):
            lettura(_riconosci(CASA), oggi, timeout=240)
    except Exception:                                            # noqa: BLE001
        pass

    # Le letture a due **devono** essere scaldate, non è un'ottimizzazione come
    # sopra: misurata, una generazione a due voci sta fra i 5 e i 30 secondi, e
    # la piattaforma taglia una chiamata MCP a 30. Dal vivo, quindi, a volte
    # non ce la farebbe — e fallirebbe in modo capriccioso, che è il peggiore:
    # funziona quando la provi e non funziona quando serve. Qui il tempo non lo
    # paga nessuno, e si può aspettare con comodo.
    _scalda_le_coppie(oggi)


def _scalda_le_coppie(oggi: date) -> None:
    casa = PERSONE.get(CASA_NOME.lower()) if INSIEME_ATTIVA else None
    if casa:
        for persona in sorted({p.nome: p for p in PERSONE.values()}.values()):
            if persona.nome == casa.nome:
                continue
            try:
                lettura_insieme(casa, persona, oggi, timeout=120)
            except Exception as errore:                          # noqa: BLE001
                avviso(f"scaldamento di {casa.nome}+{persona.nome} fallito: {errore}")


def _scalda_per_sempre() -> None:
    """Scalda oggi, poi ogni giorno nuovo, per sempre."""
    scaldato: date | None = None
    while True:
        oggi = date.today()
        if oggi != scaldato:
            _scalda()
            scaldato = oggi
        # Dieci minuti: abbastanza fitto da trovarsi svegli poco dopo la
        # mezzanotte, abbastanza rado da non pesare niente. Il confronto è
        # sulla **data**, non su un conto alla rovescia, così una macchina
        # risvegliata dalla sospensione si accorge del giorno nuovo subito.
        time.sleep(600)


if __name__ == "__main__":
    threading.Thread(target=_scalda_per_sempre, daemon=True).start()
    server.avvia()
