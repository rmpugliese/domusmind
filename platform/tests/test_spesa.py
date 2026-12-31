"""
La lista della spesa: le tre vie che portano allo stesso file.

Il robot ci scrive via MCP, la pagina via modulo HTML, un'applicazione via
JSON. Tre strade diverse, **una sola idea di cosa vuol dire togliere il latte**,
ed è questo che le prove qui sotto difendono: non che ciascuna funzioni, ma che
funzionino allo stesso modo. Il giorno in cui una delle tre si fa un'idea sua,
la lista comincia a comportarsi diversamente a seconda di chi la tocca — e nessuna
delle due versioni è sbagliata abbastanza perché qualcuno se ne accorga subito.

L'altra cosa che si difende qui è un'**assenza**: `svuota` non esiste né per il
modello né per l'API, perché non si disfa. È la condizione numero due del terzo
gradino (vedi `app/mcp.py`), e una condizione che nessuna prova controlla è un
commento.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def lista(tmp_path, monkeypatch):
    """La lista su un file suo, che non è quello di casa di nessuno."""
    from app import spesa

    monkeypatch.setattr(spesa, "PERCORSO", tmp_path / "spesa.json")
    return spesa


@pytest.fixture()
def piattaforma(tmp_path, monkeypatch, lista):
    from app import store

    monkeypatch.setattr(store, "DB_PATH", tmp_path / "prova.db")
    monkeypatch.setattr(store, "CARTELLA_IMMAGINI", tmp_path / "immagini")
    store._stato_corrente.clear()
    store._stato_detto_il.clear()
    store._da_eseguire.clear()
    store.inizializza()

    from app.main import app

    chiave_cliente = store.crea_cliente("telefono di prova")
    store.crea_admin("roby", "unapasswordlunga")

    client = TestClient(app)
    client.post("/login", data={"username": "roby", "password": "unapasswordlunga"},
                follow_redirects=False)
    return {
        "client": client,
        "cliente": {"Authorization": f"Bearer {chiave_cliente}"},
    }


# ── il modulo, che è dove sta la verità ────────────────────────────────────

def test_aggiunge_e_rilegge(lista):
    lista.aggiungi(["latte", "pane"])
    assert [v["cosa"] for v in lista.leggi()] == ["latte", "pane"]


def test_l_articolo_non_fa_un_doppione(lista):
    """«il latte» e «latte» sono la stessa cosa detta da due persone diverse."""
    lista.aggiungi(["latte"])
    esito = lista.aggiungi(["il latte"])
    assert esito["aggiunte"] == []
    assert esito["gia_c_erano"] == ["il latte"]
    assert len(lista.leggi()) == 1


def test_l_accento_non_fa_un_doppione_ma_resta_scritto(lista):
    """
    Si confronta senza accenti, si **mostra** con l'accento.

    Normalizzare per confrontare è utile; normalizzare quello che si fa vedere
    vorrebbe dire rispondere «caffe» a chi ha scritto «caffè», e una lista che
    riscrive le parole di chi la usa perde la sua unica qualità.
    """
    lista.aggiungi(["Caffè"])
    assert lista.aggiungi(["caffe"])["gia_c_erano"] == ["caffe"]
    assert [v["cosa"] for v in lista.leggi()] == ["Caffè"]


def test_toglie_per_pezzo_di_parola_se_e_uno_solo(lista):
    lista.aggiungi(["parmigiano reggiano", "pane"])
    assert lista.togli(["parmigiano"])["tolte"] == ["parmigiano reggiano"]


def test_l_esatto_batte_il_parziale(lista):
    """Con «latte» e «latte di mandorla» in lista, «latte» è «latte»."""
    lista.aggiungi(["latte", "latte di mandorla"])
    assert lista.togli(["latte"])["tolte"] == ["latte"]
    assert [v["cosa"] for v in lista.leggi()] == ["latte di mandorla"]


def test_davanti_a_due_candidati_non_indovina(lista):
    """
    **La prova più importante del file.**

    Togliere uno dei due andrebbe bene nove volte su dieci, e la decima la
    scopri davanti allo scaffale con la cosa sbagliata nel carrello. Qui si
    pretende che non tolga niente e che lo dica.
    """
    lista.aggiungi(["latte di mandorla", "latte di soia"])
    esito = lista.togli(["latte"])
    assert esito["tolte"] == []
    assert esito["ambigue"] == ["latte"]
    assert len(lista.leggi()) == 2


def test_quello_che_non_c_e_lo_dice(lista):
    assert lista.togli(["cioccolato"])["non_trovate"] == ["cioccolato"]


def test_il_tetto_rifiuta_invece_di_crescere(lista):
    lista.aggiungi([f"cosa{i}" for i in range(lista.MASSIMO)])
    assert lista.aggiungi(["una di troppo"])["rifiutate"] == ["una di troppo"]
    assert len(lista.leggi()) == lista.MASSIMO


def test_elenco_parlato_usa_la_congiunzione(lista):
    """Letto da un sintetizzatore, un elenco di sole virgole non finisce mai."""
    lista.aggiungi(["latte", "pane", "uova"])
    assert lista.elenco_parlato() == "latte, pane e uova"


# ── la pagina ──────────────────────────────────────────────────────────────

def test_la_pagina_mostra_la_lista(piattaforma, lista):
    lista.aggiungi(["latte"])
    r = piattaforma["client"].get("/spesa")
    assert r.status_code == 200
    assert "latte" in r.text


def test_la_pagina_aggiunge_piu_cose_separate_da_virgola(piattaforma, lista):
    piattaforma["client"].post("/spesa/aggiungi", data={"cose": "latte, pane, uova"},
                               follow_redirects=False)
    assert [v["cosa"] for v in lista.leggi()] == ["latte", "pane", "uova"]


def test_la_pagina_toglie(piattaforma, lista):
    lista.aggiungi(["latte", "pane"])
    piattaforma["client"].post("/spesa/togli", data={"cosa": "latte"},
                               follow_redirects=False)
    assert [v["cosa"] for v in lista.leggi()] == ["pane"]


def test_la_pagina_svuota(piattaforma, lista):
    """Svuotare si può **solo** da qui, dove c'è qualcuno che guarda."""
    lista.aggiungi(["latte", "pane"])
    piattaforma["client"].post("/spesa/svuota", follow_redirects=False)
    assert lista.leggi() == []


def test_senza_sessione_la_pagina_manda_al_login(piattaforma, lista):
    anonimo = TestClient(piattaforma["client"].app)
    r = anonimo.get("/spesa", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


# ── l'API, cioè il telefono di domani ──────────────────────────────────────

def test_l_api_vuole_la_chiave_cliente(piattaforma):
    assert piattaforma["client"].get("/api/v1/spesa").status_code == 401


def test_l_api_legge(piattaforma, lista):
    lista.aggiungi(["latte"])
    r = piattaforma["client"].get("/api/v1/spesa", headers=piattaforma["cliente"])
    assert r.status_code == 200
    assert [v["cosa"] for v in r.json()["voci"]] == ["latte"]
    assert "adesso" in r.json()


def test_l_api_riconcilia_in_una_chiamata_sola(piattaforma, lista):
    """
    Il caso vero: il telefono torna dal supermercato senza essere stato in rete,
    con cinque cose spuntate e due aggiunte da riportare insieme.
    """
    lista.aggiungi(["latte", "pane", "uova"])
    r = piattaforma["client"].post(
        "/api/v1/spesa",
        json={"togli": ["pane", "uova"], "aggiungi": ["burro", "caffè"]},
        headers=piattaforma["cliente"],
    )
    assert r.status_code == 200
    assert [v["cosa"] for v in r.json()["voci"]] == ["latte", "burro", "caffè"]


def test_l_api_toglie_prima_e_aggiunge_dopo(piattaforma, lista):
    """
    L'ordine conta: chi ha spuntato «pane» e poi ha segnato che ne serve un
    altro deve ritrovarselo in lista. Nell'ordine opposto la spunta vecchia si
    mangerebbe la voce nuova.
    """
    lista.aggiungi(["pane"])
    r = piattaforma["client"].post(
        "/api/v1/spesa",
        json={"togli": ["pane"], "aggiungi": ["pane integrale"]},
        headers=piattaforma["cliente"],
    )
    assert [v["cosa"] for v in r.json()["voci"]] == ["pane integrale"]


def test_l_api_non_sa_svuotare(piattaforma, lista):
    """
    L'assenza è la prova. Una scrittura che non si disfa non sta dove sta una
    che si disfa, e se un giorno qualcuno aggiunge `{"svuota": true}` perché
    faceva comodo, questa prova glielo dice.
    """
    lista.aggiungi(["latte", "pane"])
    piattaforma["client"].post(
        "/api/v1/spesa", json={"svuota": True}, headers=piattaforma["cliente"],
    )
    assert len(lista.leggi()) == 2
