#!/usr/bin/env python3
"""
Il cielo, calcolato: quello che si può sapere senza chiedere a nessuno.

Questo modulo non interroga niente e non ha dipendenze. Date, ore e coordinate
entrano da una parte, dall'altra escono numeri che sono **gli stessi per
chiunque li ricalcoli**: la posizione del Sole, il segno che stava sorgendo a
un certo istante in un certo posto, la fase della Luna, le tre sinusoidi del
bioritmo.

**Perché un modulo a parte.** Serve all'oroscopo, ma non è l'oroscopo: è la
parte che si può verificare. Un'effemeride sbagliata si scopre confrontandola
con chiunque altro; una frase sulla giornata no. Tenerle separate vuol dire
poter dire con precisione dove finisce il calcolo e dove comincia il racconto —
che è l'unica onestà possibile in una cosa come questa. Il salto
interpretativo resta inventato, qui come in qualunque oroscopo mai scritto; ma
parte da numeri veri invece che dal nulla, e due date di nascita diverse danno
davvero cieli diversi.

**La precisione che serve.** I segni sono larghi trenta gradi, e queste formule
— quelle a bassa precisione di Meeus — sbagliano di frazioni di grado su un
secolo. Il margine è di tre ordini di grandezza: l'unico caso in cui il
risultato è davvero incerto è una nascita a pochi minuti dal confine fra due
segni, e lì l'incertezza non è della formula, è dell'ora scritta sul
certificato.

**La trappola dell'ora.** L'ora locale va convertita in tempo universale con le
regole **di allora**, non di adesso. In Italia l'ora legale non è esistita fra
il 1949 e il 1966: una nascita d'estate in quegli anni, convertita con le
regole di oggi, sbaglia di un'ora, e un'ora sposta l'ascendente di quindici
gradi — mezzo segno. Per questo la conversione passa da `zoneinfo`, che porta
con sé la storia vera di ogni fuso, e non da un numero scritto a mano.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

#: I dodici segni, dal punto vernale, trenta gradi l'uno.
SEGNI = (
    "ariete", "toro", "gemelli", "cancro", "leone", "vergine",
    "bilancia", "scorpione", "sagittario", "capricorno", "acquario", "pesci",
)

#: L'istante di riferimento di tutte le formule: mezzogiorno del 1° gennaio
#: 2000, tempo terrestre. Si chiama J2000.
J2000 = 2451545.0


def segno_di(longitudine: float) -> str:
    """Il segno in cui cade una longitudine eclittica."""
    return SEGNI[int(longitudine % 360 // 30)]


def gradi_nel_segno(longitudine: float) -> float:
    return longitudine % 30


# ── il tempo ───────────────────────────────────────────────────────────────

def in_universale(quando: datetime, fuso: str) -> datetime:
    """
    Un'ora locale, letta con le regole del fuso **in quella data**.

    È qui che si evita l'errore descritto in testa al modulo: `ZoneInfo` sa che
    nel 1964 in Italia non c'era l'ora legale, e che dal 1966 c'è.
    """
    return quando.replace(tzinfo=ZoneInfo(fuso)).astimezone(timezone.utc)


def giorno_giuliano(quando: datetime) -> float:
    """
    Il giorno giuliano di un istante in tempo universale.

    L'algoritmo è quello di Fliegel e Van Flandern: aritmetica intera sul
    calendario gregoriano, nessun caso particolare da ricordare.
    """
    a, m = quando.year, quando.month
    if m <= 2:
        a, m = a - 1, m + 12
    A = a // 100
    B = 2 - A + A // 4
    giorno_intero = (
        math.floor(365.25 * (a + 4716))
        + math.floor(30.6001 * (m + 1))
        + quando.day + B - 1524.5
    )
    frazione = (quando.hour + quando.minute / 60 + quando.second / 3600) / 24
    return giorno_intero + frazione


def _secoli(jd: float) -> float:
    return (jd - J2000) / 36525.0


def tempo_siderale(jd: float, longitudine_est: float) -> float:
    """
    Il tempo siderale locale in gradi: quanto cielo è passato sul meridiano.

    È la quantità che lega l'orologio alla volta celeste, ed è l'unica strada
    per cui l'ora di nascita conta: cambiando l'ora cambia questa, e cambiando
    questa cambia il segno che sorge.
    """
    T = _secoli(jd)
    gmst = (
        280.46061837
        + 360.98564736629 * (jd - J2000)
        + 0.000387933 * T * T
        - T * T * T / 38710000.0
    )
    return (gmst + longitudine_est) % 360


def obliquita(jd: float) -> float:
    """L'inclinazione dell'asse terrestre, che cala di circa mezzo secondo d'arco all'anno."""
    T = _secoli(jd)
    return (
        23.439291
        - 0.0130042 * T
        - 1.64e-7 * T * T
        + 5.04e-7 * T * T * T
    )


# ── il Sole ────────────────────────────────────────────────────────────────

def longitudine_solare(jd: float) -> float:
    """
    Dove sta il Sole sull'eclittica, in gradi.

    Da qui esce il «segno zodiacale» di una persona — che è questo e nient'altro:
    in che punto dei trecentosessanta gradi stava il Sole il giorno in cui è
    nata. Calcolarlo invece di leggerlo da una tabella di date serve a una cosa
    concreta: le tabelle sbagliano di un giorno sui nati al confine, perché il
    Sole non cambia segno alla stessa ora ogni anno.
    """
    T = _secoli(jd)
    media = 280.46646 + 36000.76983 * T + 0.0003032 * T * T
    anomalia = math.radians(357.52911 + 35999.05029 * T - 0.0001537 * T * T)
    correzione = (
        (1.914602 - 0.004817 * T - 0.000014 * T * T) * math.sin(anomalia)
        + (0.019993 - 0.000101 * T) * math.sin(2 * anomalia)
        + 0.000289 * math.sin(3 * anomalia)
    )
    return (media + correzione) % 360


# ── l'ascendente ───────────────────────────────────────────────────────────

def ascendente(jd: float, latitudine: float, longitudine_est: float) -> float:
    """
    La longitudine eclittica del punto che sorge a est, in gradi.

    È il punto in cui l'eclittica taglia l'orizzonte dalla parte di levante, e
    si muove di un giro completo al giorno: **circa un segno ogni due ore**. È
    il motivo per cui l'ora di nascita conta e la data da sola no, e anche il
    motivo per cui un'ora sbagliata di sessanta minuti è un errore grosso qui e
    trascurabile sul Sole.

    La formula lega tre cose: dove è arrivato il cielo (il tempo siderale),
    quanto è inclinata l'eclittica rispetto all'equatore (l'obliquità) e quanto
    è inclinato l'orizzonte rispetto all'asse terrestre (la latitudine).
    `atan2` sceglie il quadrante da sé; farlo a mano è il punto in cui
    tradizionalmente si sbaglia di centottanta gradi, cioè di sei segni.
    """
    theta = math.radians(tempo_siderale(jd, longitudine_est))
    eps = math.radians(obliquita(jd))
    phi = math.radians(latitudine)

    y = math.cos(theta)
    x = -(math.sin(theta) * math.cos(eps) + math.tan(phi) * math.sin(eps))
    return math.degrees(math.atan2(y, x)) % 360


def ascendente_incerto(
    nascita_locale: datetime,
    fuso: str,
    latitudine: float,
    longitudine_est: float,
    incertezza_minuti: float = 0,
) -> tuple[str, str | None]:
    """
    Il segno ascendente, e **se quell'ora basta a saperlo**.

    Un'ora di nascita quasi non è mai un dato esatto: è «verso le sette», è
    quello che si ricorda in famiglia, è un'ora arrotondata su un certificato.
    L'ascendente però si muove di un segno ogni due ore circa, quindi mezz'ora
    di incertezza può valere mezzo segno — e c'è un modo giusto e uno sbagliato
    di comportarsi davanti a questo.

    Quello sbagliato è una soglia in gradi: «se è a meno di cinque gradi dal
    confine, avvisa». Non funziona, perché la velocità con cui l'eclittica
    sorge **cambia con la latitudine e con il segno**: al confine fra cancro e
    leone a 46° di latitudine l'ascendente avanza di undici gradi e mezzo
    all'ora, altrove di venti, e la stessa soglia significherebbe venti minuti
    in un caso e otto nell'altro.

    Quello giusto è ricalcolarlo agli estremi dell'incertezza che si ha
    davvero. Se agli estremi il segno è lo stesso, l'ora basta e non c'è niente
    da dire. Se cambia, **si dice**: l'incertezza non viene dal calcolo, viene
    dal dato, e buttarla via sarebbe fabbricare una certezza che nessuno ha
    mai avuto.
    """
    def al_momento(scarto_minuti: float) -> str:
        quando = nascita_locale + timedelta(minutes=scarto_minuti)
        jd = giorno_giuliano(in_universale(quando, fuso))
        return segno_di(ascendente(jd, latitudine, longitudine_est))

    centrale = al_momento(0)
    if not incertezza_minuti:
        return centrale, None

    estremi = {al_momento(-incertezza_minuti), al_momento(+incertezza_minuti)}
    altri = sorted(estremi - {centrale})
    if not altri:
        return centrale, None
    return centrale, (
        f"al confine con {' e '.join(altri)}: con l'ora di nascita nota a "
        f"{incertezza_minuti:.0f} minuti non si può dire con certezza"
    )


# ── gli angoli fra due carte ───────────────────────────────────────────────

#: Gli aspetti classici: l'angolo esatto e il nome che gli dà la tradizione.
#:
#: Qui si cambia livello, e vale la pena dirlo in chiaro perché il resto di
#: questo file non lo fa. Tutto quello che sta sopra è **calcolo**: la
#: longitudine del Sole si misura, l'ascendente si deriva da una formula, e
#: chiunque rifacendo i conti trova gli stessi numeri. Anche la differenza fra
#: due longitudini è calcolo.
#:
#: Il nome no. Che 60° si chiami «sestile» e 90° «quadratura» è **convenzione
#: astrologica**: una regola ereditata, non un fatto dimostrabile. Non la
#: inventa nessuno sul momento — è fissa, uguale per tutti, scritta da secoli —
#: ma non è della stessa stoffa dei gradi.
#:
#: Tenerli separati serve a chi legge il codice fra un anno: sopra c'è roba che
#: si verifica con un'effemeride, qui c'è roba che si verifica solo con un
#: manuale. Il significato pratico — cosa vuol dire per la giornata — sta
#: ancora più in là, e infatti non è in questo file: sta in `mcp_oroscopo`,
#: dove si decide come parlarne.
ASPETTI = (
    (0.0, "congiunzione"),
    (60.0, "sestile"),
    (90.0, "quadratura"),
    (120.0, "trigono"),
    (180.0, "opposizione"),
)

#: Quanto può scostarsi un angolo dall'esatto e contare lo stesso. Otto gradi è
#: largo ma non assurdo: la tradizione usa orbite diverse per aspetto e per
#: pianeta, e qui semplifico di proposito, perché il risultato finisce in tre
#: frasi lette a colazione e non in una perizia.
ORBITA = 8.0


def distanza(a: float, b: float) -> float:
    """L'angolo fra due longitudini, da 0 a 180 gradi.

    Non è la semplice differenza: le longitudini stanno su un cerchio, quindi
    350° e 10° distano 20°, non 340. E la distanza non ha verso — fra due punti
    di un cerchio l'angolo è uno solo, quello corto.
    """
    return abs((a - b + 180.0) % 360.0 - 180.0)


def aspetto(a: float, b: float, orbita: float = ORBITA):
    """L'aspetto fra due longitudini: `(angolo, nome, scarto)`.

    `nome` è `None` quando l'angolo non cade vicino a nessuno degli aspetti
    classici — ed è la risposta giusta, non un ripiego: due punti qualsiasi
    sono, il più delle volte, *senza* aspetto. Chi chiama deve saper dire «di
    questo non c'è niente da dire» invece di forzare il nome più vicino, che è
    il modo tipico in cui un oroscopo diventa vero per chiunque.

    `scarto` dice di quanto l'angolo manca all'esatto: serve a chi legge per
    capire se è un aspetto stretto o tirato per i capelli.
    """
    d = distanza(a, b)
    for esatto, nome in ASPETTI:
        if abs(d - esatto) <= orbita:
            return d, nome, abs(d - esatto)
    return d, None, None


# ── la Luna ────────────────────────────────────────────────────────────────

#: Un novilunio noto — 6 gennaio 2000, 18:14 UT — e la durata media del mese
#: sinodico. Bastano per la fase: l'errore sta sotto la mezza giornata, e le
#: fasi hanno nomi larghi una settimana.
NOVILUNIO = 2451550.26
MESE_SINODICO = 29.530588853

FASI = (
    (0.02, "luna nuova"),
    (0.24, "luna crescente"),
    (0.27, "primo quarto"),
    (0.49, "gibbosa crescente"),
    (0.52, "luna piena"),
    (0.74, "gibbosa calante"),
    (0.77, "ultimo quarto"),
    (0.98, "luna calante"),
    (1.01, "luna nuova"),
)


def fase_lunare(jd: float) -> tuple[str, float]:
    """Il nome della fase e quanto del ciclo è passato, da 0 a 1."""
    quota = ((jd - NOVILUNIO) % MESE_SINODICO) / MESE_SINODICO
    for limite, nome in FASI:
        if quota < limite:
            return nome, quota
    return "luna nuova", quota


def illuminazione(quota: float) -> float:
    """La frazione illuminata del disco, da 0 a 1."""
    return (1 - math.cos(2 * math.pi * quota)) / 2


# ── il bioritmo ────────────────────────────────────────────────────────────

#: I tre cicli della teoria classica, in giorni.
CICLI = {"fisico": 23, "emotivo": 28, "intellettuale": 33}


def bioritmo(nascita: date, giorno: date) -> dict[str, float]:
    """
    I tre cicli, ciascuno da -1 a +1.

    **Va detto cos'è**: la teoria dei bioritmi è pseudoscienza, smentita da
    tutte le verifiche serie che qualcuno abbia fatto. Sta qui per la stessa
    ragione per cui sta qui l'astrologia — è un passatempo — e con una
    differenza che vale la pena notare: è *deterministica*. Dalla stessa data
    di nascita esce sempre lo stesso numero, per chiunque lo calcoli, oggi e
    fra vent'anni. Non è vera, ma non è nemmeno inventata ogni volta da capo, e
    fra le due cose c'è di mezzo tutta la differenza fra questo modulo e la
    frase che ci verrà costruita sopra.
    """
    giorni = (giorno - nascita).days
    return {
        nome: math.sin(2 * math.pi * giorni / periodo)
        for nome, periodo in CICLI.items()
    }


def in_parole(valore: float) -> str:
    """Un ciclo tradotto in qualcosa che si può leggere ad alta voce."""
    if valore > 0.7:
        return "al massimo"
    if valore > 0.2:
        return "in salita"
    if valore > -0.2:
        return "in equilibrio"
    if valore > -0.7:
        return "in calo"
    return "al minimo"
