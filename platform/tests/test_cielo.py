"""
Il modulo del cielo: la parte dell'oroscopo che si può verificare.

**Perché queste prove stanno qui** e non accanto a `tools/cielo.py`: in questo
progetto c'è una suite sola, ed è questa. Un file di prove in una cartella che
nessuno esegue è un file di prove che non esiste.

**Perché esistono.** `cielo.py` è l'unico pezzo dell'oroscopo che possa essere
giusto o sbagliato: una frase sul mattino non si verifica, un'effemeride sì. E
sbaglia in un modo particolarmente cattivo — un ascendente sbagliato di sei
segni per un errore di quadrante, o di mezzo segno per un'ora legale applicata
quando non c'era, **sembra comunque un risultato plausibile**. Non c'è
un'eccezione, non c'è un valore assurdo: c'è un nome di segno al posto di un
altro. Senza una verifica indipendente, un errore così resta dentro per sempre.

La verifica indipendente è `test_all_alba_l_ascendente_e_il_sole`: non
confronta il codice con sé stesso, ma con un fatto astronomico che vale
comunque — quando il Sole è sull'orizzonte a est, il Sole *è* l'ascendente.
Se la formula sbagliasse quadrante o obliquità, quella prova cadrebbe.
"""

from __future__ import annotations

import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import cielo  # noqa: E402

#: Gorizia. Una latitudine reale dell'alto Adriatico, per le prove.
GORIZIA = (45.9411, 13.6217)


def _jd(quando: datetime, fuso: str = "Europe/Rome") -> float:
    return cielo.giorno_giuliano(cielo.in_universale(quando, fuso))


# ── la prova indipendente ──────────────────────────────────────────────────

@pytest.mark.parametrize("giorno", [
    date(1965, 12, 22),   # solstizio d'inverno, giorno corto
    date(1965, 6, 21),    # solstizio d'estate, giorno lungo
    date(1965, 3, 21),    # equinozio
    date(2026, 9, 15),    # un giorno qualunque, epoca diversa
])
def test_all_alba_l_ascendente_e_il_sole(giorno):
    """
    Nell'istante in cui il Sole sorge, l'ascendente coincide con il Sole.

    È vero per definizione — l'ascendente è il punto dell'eclittica che sta
    sorgendo, e all'alba lì c'è il Sole — e **non dipende da niente di quello
    che c'è in `cielo.py`**. Per questo è la prova che conta: lega il tempo
    siderale, l'obliquità, la latitudine e il quadrante tutti insieme, e li
    confronta con l'astronomia invece che con sé stessi.

    Si cerca il minuto in cui i due si avvicinano di più e si pretende che
    allora coincidano entro un grado. Un errore di quadrante darebbe 180 gradi
    di scarto, uno di obliquità qualche grado: nessuno dei due passerebbe.
    """
    base = datetime(giorno.year, giorno.month, giorno.day)
    migliore = min(
        (base + timedelta(minutes=m) for m in range(24 * 60)),
        key=lambda q: abs(
            (cielo.ascendente(_jd(q), *GORIZIA) - cielo.longitudine_solare(_jd(q)) + 180)
            % 360 - 180
        ),
    )
    jd = _jd(migliore)
    scarto = abs(
        (cielo.ascendente(jd, *GORIZIA) - cielo.longitudine_solare(jd) + 180) % 360 - 180
    )
    assert scarto < 1.0, f"all'alba lo scarto è {scarto:.2f}°"


def test_l_alba_geometrica_cade_dopo_quella_apparente():
    """
    E cade **dopo**, non prima: l'alba che si vede è anticipata dalla
    rifrazione atmosferica, che mostra il Sole quando è ancora sotto
    l'orizzonte. Se questa prova fallisse al contrario vorrebbe dire che il
    segno di qualcosa è girato.
    """
    base = datetime(1965, 12, 22)
    istante = min(
        (base + timedelta(minutes=m) for m in range(24 * 60)),
        key=lambda q: abs(
            (cielo.ascendente(_jd(q), *GORIZIA) - cielo.longitudine_solare(_jd(q)) + 180)
            % 360 - 180
        ),
    )
    # L'alba apparente a Gorizia quel giorno era verso le 7:51.
    assert timedelta(0) < istante - datetime(1965, 12, 22, 7, 51) < timedelta(minutes=30)


# ── il confine dell'ascendente ─────────────────────────────────────────────


# (vedi la nota in fondo al file: le prove sui temi veri restano in casa)

def test_il_confine_fra_cancro_e_leone_sta_alle_18_e_40():
    """
    Mezz'ora prima era ancora cancro, ed è il motivo per cui l'ora di nascita
    non è un dettaglio: l'ascendente cambia segno in mezz'ora.
    """
    prima = _jd(datetime(1965, 12, 22, 18, 30))
    dopo = _jd(datetime(1965, 12, 22, 18, 45))
    assert cielo.segno_di(cielo.ascendente(prima, *GORIZIA)) == "cancro"
    assert cielo.segno_di(cielo.ascendente(dopo, *GORIZIA)) == "leone"


# ── la trappola dell'ora legale ────────────────────────────────────────────

def test_nel_1964_in_italia_non_c_era_l_ora_legale():
    """
    **La trappola più cattiva di tutto il modulo.**

    Chi sottrae due ore d'estate perché «in Italia è CEST» sbaglia di
    sessanta minuti su ogni nascita fra il 1949 e il 1966, e sessanta minuti
    sono mezzo segno di ascendente. L'errore non si vede: produce un segno
    sbagliato ma esistente, su una persona che non ha modo di accorgersene.

    `zoneinfo` conosce la storia vera di ogni fuso, e questa prova pretende che
    la si usi davvero invece di scrivere un numero a mano.
    """
    estate_1964 = cielo.in_universale(datetime(1964, 7, 15, 12, 0), "Europe/Rome")
    estate_1970 = cielo.in_universale(datetime(1970, 7, 15, 12, 0), "Europe/Rome")
    # Mezzogiorno dello stesso giorno dell'anno, a sei anni di distanza, e
    # **due scarti diversi**: nel 1964 l'ora legale non c'era, nel 1970 sì
    # (tornò nel 1966). È esattamente il salto che un numero scritto a mano non
    # saprebbe fare, e in mezzo ci stanno diciassette anni di nascite.
    assert estate_1964.hour == 11, "nel 1964 l'ora legale non esisteva"
    assert estate_1970.hour == 10, "dal 1966 l'ora legale è tornata"


def test_d_inverno_lo_scarto_e_sempre_di_un_ora():
    inverno = cielo.in_universale(datetime(1965, 12, 22, 19, 0), "Europe/Rome")
    assert inverno.hour == 18


# ── l'incertezza, che si propaga invece di sparire ─────────────────────────

def test_un_ora_certa_non_produce_dubbi():
    segno, dubbio = cielo.ascendente_incerto(
        datetime(1965, 12, 22, 19, 0), "Europe/Rome", *GORIZIA, incertezza_minuti=15,
    )
    assert segno == "leone"
    assert dubbio is None


def test_un_ora_incerta_al_confine_lo_dice():
    """
    Con mezz'ora di incertezza attorno alle 19, l'ascendente potrebbe essere
    cancro: il sistema deve ammetterlo invece di scegliere.
    """
    segno, dubbio = cielo.ascendente_incerto(
        datetime(1965, 12, 22, 19, 0), "Europe/Rome", *GORIZIA, incertezza_minuti=30,
    )
    assert segno == "leone"
    assert dubbio is not None and "cancro" in dubbio


# ── la Luna ────────────────────────────────────────────────────────────────

def test_la_luna_piena_del_24_dicembre_2026():
    """
    Il plenilunio di quel giorno è alle 01:28 UTC, verificato su fonti
    astronomiche. Si pretende mezza giornata di tolleranza, che è la
    precisione dichiarata dalla formula a mese sinodico medio.
    """
    jd = cielo.giorno_giuliano(datetime(2026, 12, 24, 1, 28))
    _, quota = cielo.fase_lunare(jd)
    distanza_dal_pieno = min(abs(quota - 0.5), abs(quota + 1 - 0.5), abs(quota - 1 - 0.5))
    assert distanza_dal_pieno * cielo.MESE_SINODICO < 0.5, "più di mezza giornata di errore"
    assert cielo.illuminazione(quota) > 0.98


def test_tre_giorni_dopo_il_pieno_e_gibbosa_calante():
    jd = cielo.giorno_giuliano(datetime(2026, 12, 27, 12, 0))
    fase, quota = cielo.fase_lunare(jd)
    assert fase == "gibbosa calante"
    assert 0.80 < cielo.illuminazione(quota) < 0.95


# ── il bioritmo ────────────────────────────────────────────────────────────

def test_il_giorno_della_nascita_i_tre_cicli_sono_a_zero():
    nascita = date(1965, 12, 22)
    assert all(abs(v) < 1e-9 for v in cielo.bioritmo(nascita, nascita).values())


@pytest.mark.parametrize("ciclo,periodo", list(cielo.CICLI.items()))
def test_ogni_ciclo_torna_al_punto_di_partenza(ciclo, periodo):
    """
    Dopo un periodo esatto il valore si ripete: è una sinusoide, e se non lo
    facesse vorrebbe dire che il conto dei giorni è sbagliato.
    """
    nascita = date(1965, 12, 22)
    un_giorno = date(2026, 12, 27)
    dopo = un_giorno + timedelta(days=periodo)
    assert cielo.bioritmo(nascita, un_giorno)[ciclo] == pytest.approx(
        cielo.bioritmo(nascita, dopo)[ciclo], abs=1e-9
    )


def test_il_bioritmo_e_lo_stesso_per_chiunque_lo_ricalcoli():
    """
    È la differenza fra questo e la frase che ci viene costruita sopra: la
    teoria è pseudoscienza, ma il numero è deterministico. Non è vero, ma non
    è nemmeno inventato ogni volta da capo.
    """
    # Valori congelati, calcolati a mano dalla definizione: 22285 giorni
    # vissuti, sin(2π·22285/23) e sin(2π·22285/33). Se un giorno cambiassero,
    # vorrebbe dire che è cambiato il conto dei giorni o il periodo — e in
    # nessuno dei due casi sarebbe un miglioramento.
    atteso = cielo.bioritmo(date(1965, 12, 22), date(2026, 12, 27))
    assert (date(2026, 12, 27) - date(1965, 12, 22)).days == 22285
    assert atteso["fisico"] == pytest.approx(-0.51958, abs=1e-4)
    assert atteso["emotivo"] == pytest.approx(-0.62349, abs=1e-4)
    assert atteso["intellettuale"] == pytest.approx(0.94500, abs=1e-4)


# ── gli angoli fra due carte ───────────────────────────────────────────────

@pytest.mark.parametrize("a, b, atteso", [
    (10.0, 10.0, 0.0),
    (10.0, 70.0, 60.0),
    (70.0, 10.0, 60.0),      # la distanza non ha verso
    (350.0, 10.0, 20.0),     # scavalca lo zero: non è 340
    (10.0, 350.0, 20.0),
    (0.0, 180.0, 180.0),
    (0.0, 190.0, 170.0),     # oltre l'opposizione si riavvicina
])
def test_la_distanza_sta_su_un_cerchio(a, b, atteso):
    """
    Il caso che conta è `350 → 10`. Una sottrazione darebbe 340 gradi, che su
    un cerchio non è una distanza: quei due punti sono vicini, non lontanissimi.
    È l'errore che farebbe sparire ogni congiunzione a cavallo dell'ariete.
    """
    assert cielo.distanza(a, b) == pytest.approx(atteso, abs=1e-9)


@pytest.mark.parametrize("angolo, nome", [
    (0.0, "congiunzione"),
    (60.0, "sestile"),
    (90.0, "quadratura"),
    (120.0, "trigono"),
    (180.0, "opposizione"),
])
def test_gli_aspetti_esatti_si_riconoscono(angolo, nome):
    _, trovato, scarto = cielo.aspetto(0.0, angolo)
    assert trovato == nome
    assert scarto == pytest.approx(0.0, abs=1e-9)


def test_dentro_l_orbita_vale_e_fuori_no():
    assert cielo.aspetto(0.0, 67.0)[1] == "sestile"      # 7 gradi di scarto
    assert cielo.aspetto(0.0, 69.0)[1] is None           # 9: fuori


def test_senza_aspetto_non_si_inventa_il_piu_vicino():
    """
    La proprietà più importante di tutto il file, e la più facile da perdere:
    due punti qualsiasi, il più delle volte, **non** formano nessun angolo
    notevole. Un codice che restituisse comunque il nome più vicino darebbe a
    ogni coppia di persone un elenco pieno di aspetti, e un oroscopo vero per
    chiunque — che è l'unica cosa che questo progetto cerca di non fare.
    """
    angolo, nome, scarto = cielo.aspetto(0.0, 100.0)
    assert nome is None and scarto is None
    assert angolo == pytest.approx(100.0)


# Qui stavano due prove costruite su date di nascita reali: il codice veniva
# confrontato con carte calcolate a mano, decenni fa, con le effemeridi di
# carta. Erano le prove piu` solide di questo modulo, perche' due strade
# indipendenti che arrivano allo stesso segno valgono piu` di qualunque
# asserzione scritta da chi ha scritto il codice.
#
# **Non sono in questo repository, e non e` un ripensamento sulla qualita`.**
# Data, ora e luogo di nascita identificano una persona, e una di quelle
# persone non e` l'autore. Restano nell'installazione di casa, dove sono
# nate; qui non ci sono mai entrate.

def test_il_22_ottobre_e_ancora_bilancia_non_scorpione():
    """
    Il caso al confine, che e` il motivo per cui si calcola invece di
    consultare una tabella: il 22 ottobre il Sole e` ancora in bilancia, a un
    grado dalla fine, ed entra in scorpione **24 ore dopo**. Diverse tabelle
    di date fanno finire la bilancia il 22 e sbaglierebbero di un segno.

    L'anno qui non conta — il confine cade intorno al 22 ottobre sempre — e
    infatti e` un anno qualunque: la prova riguarda l'astronomia, non una
    persona.
    """
    jd = cielo.giorno_giuliano(
        cielo.in_universale(datetime(2026, 10, 22, 12, 0), "Europe/Rome")
    )
    sole = cielo.longitudine_solare(jd)
    assert cielo.segno_di(sole) == "bilancia"
    assert cielo.gradi_nel_segno(sole) == pytest.approx(29.02, abs=0.05)
