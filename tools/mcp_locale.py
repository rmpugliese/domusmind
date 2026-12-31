#!/usr/bin/env python3
"""
Server MCP `locale`: le cose di questo posto, da fonti dichiarate.

Due strumenti, e un criterio per cui stanno insieme. Non è l'argomento —
farmacie e meteo non c'entrano niente l'uno con l'altro — è il **grado di
fiducia**: fonti mirate, nessuna credenziale, nessun testo libero in arrivo, e
di casa esce solo il nome di un comune. La ricerca sul web è di un'altra
specie su tutte e quattro le colonne, e sta in un server suo che si può
spegnere con una riga senza toccare questo.

    farmacie_aperte(comune?, quando?)   farmaciediturno.org
    meteo(quando?, comune?)             open-meteo.com

**Nessuna delle due ha una chiave**, e nessuna delle due va registrata.

Configurazione nel `.env` del progetto:

    CASA_COMUNE=<il comune>        # dove siamo, quando nessuno dice dove
    FARMACIE_QUANTE=3
    FARMACIE_CACHE_ORE=1
    METEO_CACHE_MINUTI=30

Avvio (lo fa la piattaforma, da `platform/mcp.json`):

    python3 ../tools/mcp_locale.py
"""

from __future__ import annotations

import re
import sys
import urllib.parse
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mcp_comune import (  # noqa: E402
    CIELO, Cache, Server, carica_env, dove, numero, previsioni, scarica, testo,
)

carica_env()

#: Il comune di casa: si usa quando la domanda non dice dove. `CASA_COMUNE` è
#: il nome nuovo; `FARMACIE_INDIRIZZO` resta perché era già nel `.env` di chi
#: ha questo sistema in funzione, e cambiare un nome di configurazione sotto i
#: piedi di un impianto che gira è il modo di romperlo in silenzio.
#:
#: **Nessun valore di ripiego**, di proposito. Prima c'era `"Trieste"`, e non
#: si sarebbe usato mai finché il `.env` è a posto — ma il giorno in cui la
#: variabile sparisse per un errore di battitura, il robot avrebbe risposto con
#: le farmacie di una città a quindici chilometri **senza dire niente**. È la
#: stessa forma di guasto che questo progetto ha passato mesi a togliere di
#: mezzo: qualcosa che non sa e risponde lo stesso. Meglio ammetterlo.
CASA = testo("CASA_COMUNE") or testo("FARMACIE_INDIRIZZO")

SENZA_CASA = (
    "Non so dove sia casa: manca `CASA_COMUNE` nel file .env del progetto. "
    "Dillo a chi te lo ha chiesto — senza quello non posso cercare né le "
    "farmacie né il tempo, e non voglio rispondere per un posto a caso."
)

server = Server("locale")


# ── farmacie ───────────────────────────────────────────────────────────────

RICERCA_FARMACIE = "https://www.farmaciediturno.org/ricercaditurno.asp"

QUANTE = max(1, int(numero("FARMACIE_QUANTE", 3)))
cache_farmacie = Cache("farmacie", numero("FARMACIE_CACHE_ORE", 1) * 3600)

#: L'ora a cui si guarda quando la domanda è «stanotte». Le 23 sono il momento
#: in cui le farmacie normali hanno chiuso e resta solo chi è di turno.
ORA_NOTTE = 2300

# I microdata di schema.org, non la grafica: sono attributi semantici, e
# cambiano molto più di rado dell'aspetto della pagina.
_BOX = re.compile(
    r'<div itemscope itemtype="https://schema\.org/Pharmacy".*?(?=<div itemscope|</body|$)',
    re.S,
)
_CAMPI = {
    "nome": re.compile(r'itemprop="name"[^>]*>(.*?)</span>', re.S),
    "via": re.compile(r'itemprop="streetAddress"[^>]*>(.*?)</span>', re.S),
    "comune": re.compile(r'itemprop="addressLocality"[^>]*>(.*?)</span>', re.S),
}
_STATO = re.compile(r'class="btorario[^"]*">([^<]+)<')
_ORARI = re.compile(r"class='orario'>(.*?)</a>", re.S)
_DISTANZA = re.compile(r"Distanza stimata:\s*<b>([\d,]+)</b>\s*km")
_TELEFONO = re.compile(r'href="tel:(\d+)"')

#: Il sito lo dice con parole sue quando il comune non esiste. Riconoscerlo
#: serve a non confondere «hai sbagliato il nome» con «non so più leggere la
#: pagina»: sono due guasti diversi e portano a due rimedi diversi.
_INDIRIZZO_NON_VALIDO = "indirizzo che hai indicato non"


def _pulisci(html: str) -> str:
    import html as libreria
    return re.sub(r"\s+", " ", libreria.unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def _orario_farmacie(adesso: datetime, quando: str) -> tuple[int, str]:
    """
    L'ora da chiedere al modulo — `1630` per le 16:30 — e come dirla.

    Arrotondata alla **mezz'ora precedente**: chiedere quella successiva
    vorrebbe dire farsi dire chi sarà aperto fra poco invece di chi è aperto
    adesso, e chi ha bisogno di una farmacia la vuole adesso.

    «Stanotte» è nato da un errore vero: senza questo parametro, alla domanda
    «qual è la farmacia di turno stanotte?» lo strumento rispondeva con chi era
    aperto **alle cinque del pomeriggio**, e il modello presentava quel
    risultato come se fosse la farmacia notturna. Uno strumento che sa
    rispondere a una domanda sola, interrogato su un'altra, non produce un
    errore: produce una risposta plausibile e sbagliata.
    """
    if quando == "stanotte" and adesso.hour >= 6:
        return ORA_NOTTE, "stanotte alle 23:00"
    return adesso.hour * 100 + (30 if adesso.minute >= 30 else 0), \
        f"adesso, alle {adesso:%H:%M}"


def _estrai_farmacie(pagina: str) -> list[dict[str, str]] | None:
    """
    Le farmacie trovate, oppure `None` se **la pagina non è quella attesa**.

    Zero farmacie perché il comune non esiste è una risposta; zero farmacie
    perché il sito ha cambiato l'HTML è un guasto — e riferirlo come «nessuna
    farmacia aperta» a qualcuno che sta male di notte sarebbe il peggior modo
    di sbagliare che questo sistema abbia a disposizione.
    """
    if "Risultato della ricerca" not in pagina:
        return None

    trovate = []
    for blocco in _BOX.findall(pagina)[:QUANTE]:
        scheda = {
            chiave: _pulisci(m.group(1)) if (m := espressione.search(blocco)) else ""
            for chiave, espressione in _CAMPI.items()
        }
        scheda["stato"] = m.group(1).strip() if (m := _STATO.search(blocco)) else ""
        scheda["orari"] = _pulisci(m.group(1)) if (m := _ORARI.search(blocco)) else ""
        scheda["distanza"] = m.group(1) if (m := _DISTANZA.search(blocco)) else ""
        scheda["telefono"] = m.group(1) if (m := _TELEFONO.search(blocco)) else ""
        if scheda["nome"]:
            trovate.append(scheda)
    return trovate


def _orari_leggibili(grezzo: str) -> str:
    """
    Gli orari come li direbbe una persona: dal sito arrivano attaccati —
    «Apertura: 8:30-19:30 Turno*: 0:00-19:30» — e l'asterisco è il richiamo a
    una nota che qui non c'è.
    """
    return re.sub(r"\s*Turno:\s*", ", di turno ", grezzo.replace("*", "").strip()).rstrip(" ,")


def _frase_farmacia(scheda: dict[str, str], prima: bool) -> str:
    dove = f"{scheda['via']}, {scheda['comune']}".strip(", ")
    pezzi = [f"{'La più vicina è' if prima else 'Poi c’è'} la farmacia {scheda['nome']}, in {dove}"]
    if scheda["distanza"]:
        pezzi.append(f"a {scheda['distanza']} chilometri")
    frase = ", ".join(pezzi) + "."
    if orari := _orari_leggibili(scheda["orari"]):
        frase += f" {orari}."
    if scheda["telefono"]:
        frase += f" Telefono {scheda['telefono']}."
    return frase


@server.strumento(
    "farmacie_aperte",
    "Dice quali farmacie sono aperte vicino a casa, con indirizzo, distanza, "
    "orario e numero di telefono. Di notte e nei giorni festivi sono le farmacie "
    "di turno. Usalo quando qualcuno chiede di una farmacia aperta, di turno, o "
    "dove comprare un medicinale. **Riporta quello che lo strumento risponde "
    "senza cambiarne l'orario di riferimento**: se hai chiesto le farmacie di "
    "adesso, non presentarle come quelle di stanotte.",
    {
        "comune": {
            "type": "string",
            "description": f"Nome del comune dove cercare. Se non viene detto "
                           f"nessun luogo, ometti questo parametro: si cerca "
                           f"vicino a casa ({CASA or 'non configurata'}).",
        },
        "quando": {
            "type": "string",
            "enum": ["adesso", "stanotte"],
            "description": "«adesso» per chi è aperto in questo momento; "
                           "«stanotte» quando la domanda riguarda la notte, il "
                           "turno notturno o le ore in cui le farmacie sono "
                           "normalmente chiuse.",
        },
    },
)
def farmacie_aperte(comune: str = "", quando: str = "adesso") -> str:
    comune = (comune or "").strip() or CASA
    if not comune:
        return SENZA_CASA
    adesso = datetime.now()
    orario, momento = _orario_farmacie(adesso, (quando or "adesso").strip().lower())
    chiave = f"{comune.lower()}|{adesso:%Y-%m-%d}|{orario}"

    if (pronta := cache_farmacie.leggi(chiave)) is not None:
        return pronta

    try:
        pagina = scarica(RICERCA_FARMACIE, {
            "indirizzo": comune, "giorno": 1, "orario": orario,
            "md": "Avvia la ricerca",
        })
    except Exception as errore:                                     # noqa: BLE001
        # **Mai inventare, e mai tacere il motivo.** Chi legge questa frase è il
        # modello, che la trasformerà in una risposta: deve poter dire «non
        # riesco a controllare», non «non ci sono farmacie aperte».
        return (f"Non sono riuscito a consultare l'elenco delle farmacie ({errore}). "
                f"Dillo a chi te lo ha chiesto: l'informazione non è disponibile "
                f"in questo momento, non è che non ci siano farmacie aperte.")

    if _INDIRIZZO_NON_VALIDO in pagina:
        return (f"«{comune}» non è un comune che il servizio conosce. "
                f"Chiedi il nome del paese e riprova.")

    trovate = _estrai_farmacie(pagina)
    if trovate is None:
        return ("Non sono riuscito a leggere l'elenco delle farmacie: la pagina di "
                "farmaciediturno.org è cambiata. Dillo a chi te lo ha chiesto — "
                "l'informazione non è disponibile, non è che non ci siano farmacie aperte.")
    if not trovate:
        return f"Nessuna farmacia trovata per «{comune}»."

    testa = f"Farmacie aperte {momento}, {adesso:%d/%m/%Y}, vicino a {comune}"
    if any(s["stato"] == "TURNO" for s in trovate):
        testa += " (a quell'ora sono quelle di turno)"
    righe = [testa + ":"] + [_frase_farmacia(s, i == 0) for i, s in enumerate(trovate)]
    righe.append("Fonte: farmaciediturno.org. Conviene telefonare prima di uscire.")

    risposta = " ".join(righe)
    cache_farmacie.scrivi(chiave, risposta)
    return risposta


# ── meteo ──────────────────────────────────────────────────────────────────

# Il posto, i codici del cielo e la chiamata a open-meteo stanno in
# `mcp_comune.py` da quando hanno un secondo cliente (l'oroscopo). Qui resta
# quello che è proprio di questo server: **come si dice una previsione a
# voce**, che è una decisione sua e non del modulo condiviso.

cache_meteo = Cache("meteo", numero("METEO_CACHE_MINUTI", 30) * 60)


@server.strumento(
    "meteo",
    "Dice che tempo fa adesso, oggi o domani. Usalo quando qualcuno chiede del "
    "tempo, della pioggia, della temperatura — **e anche quando la domanda "
    "dipende dal tempo senza nominarlo**: se serve l'ombrello, se conviene "
    "stendere il bucato, se si può uscire o annaffiare, come vestirsi, se fa "
    "freddo. In tutti questi casi consulta prima e rispondi dopo, invece di dare "
    "un consiglio generico. Se non viene nominato nessun posto è il tempo di casa.",
    {
        "quando": {
            "type": "string",
            "enum": ["adesso", "oggi", "domani"],
            "description": "«adesso» per la temperatura in questo momento, "
                           "«oggi» o «domani» per la giornata intera.",
        },
        "comune": {
            "type": "string",
            "description": f"Nome del comune. Se non viene nominato nessun posto, "
                           f"ometti questo parametro: si intende casa ({CASA or 'non configurata'}).",
        },
    },
)
def meteo(quando: str = "oggi", comune: str = "") -> str:
    comune = (comune or "").strip() or CASA
    if not comune:
        return SENZA_CASA
    quando = (quando or "oggi").strip().lower()
    if quando not in ("adesso", "oggi", "domani"):
        quando = "oggi"

    chiave = f"{comune.lower()}|{quando}|{datetime.now():%Y-%m-%d %H}"
    if (pronta := cache_meteo.leggi(chiave)) is not None:
        return pronta

    try:
        luogo = dove(comune)
    except Exception as errore:                                     # noqa: BLE001
        return (f"Non sono riuscito a cercare il posto ({errore}). Dillo a chi te "
                f"lo ha chiesto: non è che non ci siano previsioni, è che non "
                f"riesco a consultarle.")
    if luogo is None:
        return f"Non so dove sia «{comune}». Chiedi il nome del comune e riprova."

    latitudine, longitudine, nome = luogo
    try:
        dati = previsioni(latitudine, longitudine)
    except Exception as errore:                                     # noqa: BLE001
        return (f"Non sono riuscito a consultare le previsioni ({errore}). Dillo a "
                f"chi te lo ha chiesto: l'informazione non è disponibile adesso.")

    try:
        if quando == "adesso":
            corrente = dati["current"]
            risposta = (
                f"A {nome} adesso ci sono {round(corrente['temperature_2m'])} gradi, "
                f"{CIELO.get(corrente['weather_code'], 'tempo incerto')}. "
                f"Fonte: open-meteo.com."
            )
        else:
            giorno = 0 if quando == "oggi" else 1
            g = dati["daily"]
            pioggia = g["precipitation_probability_max"][giorno]
            risposta = (
                f"{'Oggi' if giorno == 0 else 'Domani'} a {nome}: "
                f"{CIELO.get(g['weather_code'][giorno], 'tempo incerto')}, "
                f"da {round(g['temperature_2m_min'][giorno])} a "
                f"{round(g['temperature_2m_max'][giorno])} gradi"
            )
            # La probabilità di pioggia si dice **solo quando cambia qualcosa**:
            # «zero per cento di pioggia» è rumore in una giornata di sole, e chi
            # ascolta deve tenere a mente un numero che non gli serve.
            if pioggia is not None and pioggia >= 20:
                risposta += f", con il {pioggia} per cento di probabilità di pioggia"
            risposta += ". Fonte: open-meteo.com."
    except (KeyError, IndexError, TypeError) as errore:
        # La forma della risposta è cambiata: è un guasto, e va detto come tale
        # invece di produrre una previsione a metà.
        return (f"Le previsioni sono arrivate in una forma che non so leggere "
                f"({errore}). Dillo a chi te lo ha chiesto.")

    cache_meteo.scrivi(chiave, risposta)
    return risposta


def verifica(luogo: str) -> None:
    """
    Controlla che un nome di posto funzioni su **entrambe** le fonti.

    Serve a scegliere cosa scrivere in `CASA_COMUNE`, e non è pedanteria: le
    due fonti accettano cose diverse. Nessuna delle due prende via e numero
    civico — vogliono un nome di località — ma **le frazioni sono un caso di
    mezzo, e cambiano il risultato**: misurato su un comune sparso, dal nome
    del comune la farmacia più vicina risultava a 2,3 km, dal nome della
    frazione in cui si sta davvero ne risultava un'altra a 4,5. Il punto di
    partenza conta.

    E **alcune frazioni le conosce solo il meteo**: esistono per open-meteo e
    non per farmaciediturno, che risponde con un elenco di un'altra zona senza
    dire che non ha capito. Scoprirlo qui costa dieci secondi; scoprirlo la
    notte in cui serve una farmacia, molto di più.

        python3 tools/mcp_locale.py --verifica "<nome del posto>"
    """
    print(f"Verifica di «{luogo}»\n")
    esiti: dict[str, bool] = {}

    try:
        pagina = scarica(RICERCA_FARMACIE, {
            "indirizzo": luogo, "giorno": 1, "orario": 1000, "md": "Avvia la ricerca",
        })
        if _INDIRIZZO_NON_VALIDO in pagina:
            esiti["farmacie"] = False
            print("  farmacie  ✗  il servizio non conosce questo nome")
        else:
            trovate = _estrai_farmacie(pagina) or []
            esiti["farmacie"] = bool(trovate)
            if trovate:
                # La distanza manca quando la farmacia è nella località stessa:
                # è un'assenza che significa «qui», non un dato perduto.
                quanto = f"a {trovate[0]['distanza']} km" if trovate[0]["distanza"] else "in paese"
                print(f"  farmacie  ✓  {trovate[0]['nome']} {quanto}")
            else:
                print("  farmacie  ✗  nessun risultato")
    except Exception as errore:                                     # noqa: BLE001
        esiti["farmacie"] = False
        print(f"  farmacie  ✗  {errore}")

    try:
        posto = dove(luogo)
        esiti["meteo"] = posto is not None
        print(f"  meteo     ✓  {posto[2]} ({posto[0]:.3f}, {posto[1]:.3f})"
              if posto else "  meteo     ✗  posto non trovato")
    except Exception as errore:                                     # noqa: BLE001
        esiti["meteo"] = False
        print(f"  meteo     ✗  {errore}")

    # Il verdetto guarda quello che è successo. La prima versione stampava
    # «due spunte» comunque, anche sotto una croce — cioè uno strumento di
    # verifica che afferma senza guardare la misura, che è precisamente la
    # cosa che questo comando serve a evitare.
    if all(esiti.values()):
        print(f"\n→ «{luogo}» funziona su entrambe: si può mettere in CASA_COMUNE.")
    else:
        mancano = ", ".join(nome for nome, ok in esiti.items() if not ok)
        print(f"\n→ «{luogo}» NON va bene per: {mancano}.")
        print("  In CASA_COMUNE va un nome che funzioni su tutte e due — di solito "
              "il comune,\n  non la frazione. Le frazioni si possono sempre nominare "
              "a voce nella domanda.")


if __name__ == "__main__":
    if "--verifica" in sys.argv:
        indice = sys.argv.index("--verifica")
        verifica(" ".join(sys.argv[indice + 1:]) or CASA)
    else:
        server.avvia()
