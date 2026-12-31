"""
La porta dei clienti: autenticazione, sola lettura, e soprattutto **i tempi**.

Le prove sui tempi sono la ragione per cui questo file esiste. Che un elenco di
dispositivi torni è facile da verificare a occhio; che l'età di una posizione
sia l'età della posizione e non l'età dell'ultimo contatto non si vede
guardando, e ne basta una sola sbagliata perché un cruscotto dichiari fresco un
dato di un'ora prima.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture()
def piattaforma(tmp_path, monkeypatch):
    """Una piattaforma con un database vuoto e un dispositivo accoppiato."""
    from app import store

    monkeypatch.setattr(store, "DB_PATH", tmp_path / "prova.db")
    monkeypatch.setattr(store, "CARTELLA_IMMAGINI", tmp_path / "immagini")
    # **Tutto quello che la piattaforma tiene in memoria va svuotato**, non
    # solo lo stato. La coda delle esecuzioni immediate sopravvive fra una
    # prova e l'altra: un comando lasciato in coda da una prova precedente
    # veniva prelevato da quella dopo, che marcava come consegnato un
    # identificativo di un altro database. La prova falliva nella suite e
    # passava da sola — il sintomo che non è il codice a essere instabile, è
    # l'isolamento a mancare.
    store._stato_corrente.clear()
    store._stato_detto_il.clear()
    store._da_eseguire.clear()
    store.inizializza()

    from app.main import app

    chiave_dispositivo = store.registra_dispositivo(
        "temi-prova", "robot.temi", "temi di prova"
    )
    store.salva_manifest("temi-prova", {
        "capabilities": [{"name": "goto_location"}, {"name": "manda_mappa"}],
        "state": [],
        "events": [{"name": "cassetto_aperto"}],
        "context": {"locations": ["farmacia", "stanza paziente"]},
    })
    chiave_cliente = store.crea_cliente("prova")

    return {
        "client": TestClient(app),
        "store": store,
        "cliente": {"Authorization": f"Bearer {chiave_cliente}"},
        "dispositivo": {"Authorization": f"Bearer {chiave_dispositivo}"},
    }


# ── la credenziale ─────────────────────────────────────────────────────────

def test_senza_chiave_non_si_legge(piattaforma):
    r = piattaforma["client"].get("/api/v1/vista/dispositivi")
    assert r.status_code == 401


def test_la_chiave_di_un_dispositivo_non_apre_la_porta_dei_clienti(piattaforma):
    """
    **Le tre credenziali non si sostituiscono a vicenda.** Se la chiave di un
    robot aprisse anche la lettura, revocare O.C.I.O. non basterebbe a togliergli
    l'accesso, e la separazione sarebbe solo apparente.
    """
    r = piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["dispositivo"]
    )
    assert r.status_code == 401


def test_una_chiave_revocata_non_legge_piu(piattaforma):
    store = piattaforma["store"]
    assert piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    ).status_code == 200

    store.revoca_cliente(store.elenco_clienti()[0]["id"])

    assert piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    ).status_code == 401


def test_revocare_un_cliente_non_tocca_i_dispositivi(piattaforma):
    """È il motivo per cui i clienti hanno una tabella loro."""
    store = piattaforma["store"]
    store.revoca_cliente(store.elenco_clienti()[0]["id"])

    r = piattaforma["client"].post(
        "/api/v1/battito",
        json={"device_id": "temi-prova"},
        headers=piattaforma["dispositivo"],
    )
    assert r.status_code == 200


# ── i tempi, che sono il punto ─────────────────────────────────────────────

def test_ogni_risposta_dice_quando_e_stata_costruita(piattaforma):
    r = piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    )
    assert "adesso" in r.json()


def test_lo_stato_mai_riferito_ha_eta_nulla_non_zero(piattaforma):
    """
    `None` e `0` sono due affermazioni diverse: «non lo so» e «adesso». Un
    cruscotto che le confonde mostra un pallino verde su un dispositivo che non
    ha mai parlato.
    """
    r = piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    )
    stato = r.json()["dispositivi"][0]["stato"]
    assert stato["quando"]["istante"] is None
    assert stato["quando"]["eta_s"] is None
    assert stato["dati"] == {}


def test_eta_dello_stato_distinta_da_eta_del_contatto(piattaforma):
    """
    **Il difetto che questa prova esiste per impedire.**

    Un dispositivo che carica una fotografia aggiorna `last_seen_at` senza dire
    niente di sé. Se l'età dello stato venisse da lì, una posizione di un'ora
    prima risulterebbe appena riferita — e nessuno lo noterebbe, perché il
    numero c'è ed è plausibile.
    """
    store = piattaforma["store"]

    # Il battito: dice dove si trova. Qui lo stato nasce.
    piattaforma["client"].post(
        "/api/v1/battito",
        json={"device_id": "temi-prova", "location": "farmacia", "battery": 71},
        headers=piattaforma["dispositivo"],
    )
    # Lo si invecchia a mano di mezz'ora: è il solo modo di provare un'età
    # senza far aspettare la suite.
    vecchio = (datetime.now(timezone.utc) - timedelta(minutes=30)).isoformat()
    store._stato_detto_il["temi-prova"] = vecchio

    # Poi il dispositivo parla di nuovo, ma **non** del suo stato: una qualunque
    # chiamata autenticata muove `last_seen_at`.
    store.segna_visto("temi-prova", "127.0.0.1")

    d = piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    ).json()["dispositivi"][0]

    assert d["contatto"]["eta_s"] < 5, "il contatto è appena avvenuto"
    assert d["stato"]["quando"]["eta_s"] > 1700, "la posizione è di mezz'ora fa"
    assert d["stato"]["dati"]["location"] == "farmacia"
    assert d["stato"]["dati"]["batteria"] == 71


def test_un_istante_illeggibile_non_fa_cadere_la_risposta(piattaforma):
    piattaforma["store"]._stato_detto_il["temi-prova"] = "non è una data"
    piattaforma["store"]._stato_corrente["temi-prova"] = {"location": "farmacia"}

    r = piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    )
    assert r.status_code == 200
    assert r.json()["dispositivi"][0]["stato"]["quando"]["eta_s"] is None


# ── quello che il dispositivo dichiara, contro quello che fa ───────────────

def test_dichiarato_e_riferito_restano_distinti(piattaforma):
    """
    Il temi dichiara `state: []` e manda comunque posizione e batteria. La
    differenza è reale: esporre solo il dichiarato mostrerebbe un robot che non
    riferisce niente, esporre solo il riferito nasconderebbe che il manifest è
    incompleto. Si vedono entrambi.
    """
    piattaforma["client"].post(
        "/api/v1/battito",
        json={"device_id": "temi-prova", "location": "farmacia", "battery": 71},
        headers=piattaforma["dispositivo"],
    )
    d = piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    ).json()["dispositivi"][0]

    assert d["dichiara"]["stato"] == []
    assert set(d["stato"]["dati"]) >= {"location", "batteria"}
    assert d["dichiara"]["luoghi"] == ["farmacia", "stanza paziente"]
    assert "manda_mappa" in d["dichiara"]["capacita"]


# ── eventi ─────────────────────────────────────────────────────────────────

def test_gli_eventi_portano_i_dati_grezzi(piattaforma):
    """O-2: l'evidenza dietro una segnalazione, non il suo riassunto."""
    piattaforma["store"].registra_evento(
        "temi-prova", "person_on_floor", {"margine": -0.057, "altezza_m": 0.31},
    )
    e = piattaforma["client"].get(
        "/api/v1/vista/eventi", headers=piattaforma["cliente"]
    ).json()["eventi"][0]

    assert e["tipo"] == "person_on_floor"
    assert e["dati"]["margine"] == -0.057
    assert e["quando"]["eta_s"] is not None


def test_il_tetto_sugli_eventi_e_applicato(piattaforma):
    r = piattaforma["client"].get(
        "/api/v1/vista/eventi?quanti=9999", headers=piattaforma["cliente"]
    )
    assert r.status_code == 422


def test_il_totale_conservato_non_e_il_numero_restituito(piattaforma):
    for _ in range(5):
        piattaforma["store"].registra_evento("temi-prova", "call_started", None)
    r = piattaforma["client"].get(
        "/api/v1/vista/eventi?quanti=2", headers=piattaforma["cliente"]
    ).json()
    assert len(r["eventi"]) == 2
    assert r["totale_conservati"] == 5


# ── immagini ───────────────────────────────────────────────────────────────

def test_elenco_immagini_senza_byte_e_con_il_filo_verso_l_azione(piattaforma):
    piattaforma["store"].salva_immagine(
        device_id="temi-prova", jpeg=b"\xff\xd8\xff\xd9",
        larghezza=640, altezza=480, action_id="a-7",
    )
    i = piattaforma["client"].get(
        "/api/v1/vista/immagini", headers=piattaforma["cliente"]
    ).json()["immagini"][0]

    assert "dati" not in i and "base64" not in i
    assert i["azione_id"] == "a-7"
    assert i["file"].endswith(f"/immagini/{i['id']}/file")

    r = piattaforma["client"].get(i["file"], headers=piattaforma["cliente"])
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"


def test_una_riga_senza_file_lo_dice(piattaforma):
    """
    Una cancellazione interrotta lascia la riga e toglie il file. Restituire un
    quadrato vuoto renderebbe quello stato invisibile.
    """
    store = piattaforma["store"]
    id_img = store.salva_immagine(
        device_id="temi-prova", jpeg=b"\xff\xd8\xff\xd9",
        larghezza=640, altezza=480, action_id=None,
    )
    (store.CARTELLA_IMMAGINI / store.immagine(id_img)["file"]).unlink()

    r = piattaforma["client"].get(
        f"/api/v1/vista/immagini/{id_img}/file", headers=piattaforma["cliente"]
    )
    assert r.status_code == 410


# ── la mappa ───────────────────────────────────────────────────────────────

def _mappa_finta() -> dict:
    larghezza, altezza = 4, 3
    celle = bytes([0] * (larghezza * altezza))
    import base64
    return {
        "map_id": "abc", "larghezza": larghezza, "altezza": altezza,
        "risoluzione": 0.05, "origine_x": -3.75, "origine_y": -11.9,
        "codifica": "255=ignoto, 0=libero, 70=dintorni, 100=occupato",
        "griglia": base64.b64encode(celle).decode(),
        "punti": [{"nome": "farmacia", "x": 0.467, "y": 0.470, "theta": -3.142}],
        "muri": [[{"x": 0.0, "y": 0.0}, {"x": 1.0, "y": 0.0}]],
    }


def test_senza_mappa_si_dice_invece_di_restituire_vuoto(piattaforma):
    r = piattaforma["client"].get(
        "/api/v1/vista/mappa/temi-prova", headers=piattaforma["cliente"]
    )
    assert r.status_code == 404


def test_la_griglia_resta_fuori_salvo_richiesta(piattaforma):
    piattaforma["store"].scrivi_mappa("temi-prova", _mappa_finta())

    m = piattaforma["client"].get(
        "/api/v1/vista/mappa/temi-prova", headers=piattaforma["cliente"]
    ).json()["mappa"]
    assert "griglia" not in m
    assert m["risoluzione"] == 0.05
    assert m["punti"][0]["nome"] == "farmacia"
    assert len(m["muri"]) == 1
    assert m["ricevuta"]["eta_s"] is not None

    m = piattaforma["client"].get(
        "/api/v1/vista/mappa/temi-prova?griglia=true", headers=piattaforma["cliente"]
    ).json()["mappa"]
    assert "griglia" in m


def test_lo_sfondo_e_un_png_e_si_raggiunge(piattaforma):
    """
    **La rotta dell'immagine non deve essere mangiata da quella generica.** Con
    `/mappa/{device_id}.png` il segmento variabile cattura anche l'estensione e
    questa prova fallisce con un 404 o con un JSON al posto del PNG.
    """
    piattaforma["store"].scrivi_mappa("temi-prova", _mappa_finta())
    indirizzo = piattaforma["client"].get(
        "/api/v1/vista/mappa/temi-prova", headers=piattaforma["cliente"]
    ).json()["mappa"]["sfondo"]

    r = piattaforma["client"].get(indirizzo, headers=piattaforma["cliente"])
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content.startswith(b"\x89PNG\r\n\x1a\n")


# ── sola lettura ───────────────────────────────────────────────────────────

def test_la_porta_dei_clienti_non_espone_scritture(piattaforma):
    """
    Comandare è P3, e deve restare un'altra cosa. Un errore qui fa vedere un
    numero sbagliato; un errore là fa muovere un robot in una stanza con dentro
    una persona.

    **Si guarda il router, non `app.routes`.** La prima versione scorreva
    `app.routes` e su FastAPI 0.141 — quella che la piattaforma usa davvero in
    produzione — non trovava **niente**: le rotte incluse compaiono lì come
    oggetti `_IncludedRouter` senza `.path`. La prova passava perché non
    controllava nulla, che è indistinguibile da una prova che controlla e
    approva. L'asserzione sul numero è lì apposta perché non possa ricapitare.
    """
    from app.vista import router

    scritture = sorted(r.path for r in router.routes
                       if not set(r.methods) <= {"GET", "HEAD"})
    # **Tre, e sappiamo quali.** Era una sola, e questo commento diceva che
    # «cambiare un'impostazione» avrebbe dovuto far fallire la prova. Le altre
    # due sono state ammesse di proposito, e vale la pena scrivere la
    # distinzione invece di allargare e basta:
    #
    # * `/comandi` fa **succedere qualcosa nel mondo fisico** — un robot si
    #   muove in una stanza dove può esserci una persona. È il rischio contro
    #   cui questo confine è stato tirato.
    # * `/comandi/ferma` è il suo rimedio, e perciò non è un'eccezione al
    #   confine ma una sua conseguenza: concedere di mandare il robot da
    #   qualche parte senza concedere di richiamarlo lascia l'interruttore
    #   sulla pagina del tecnico, mentre chi guarda ha aperto il cruscotto.
    # * `/conservazione` cambia per quanti giorni restano fotografie e
    #   registro. Non muove niente, non apre niente, non mostra niente a
    #   nessuno. Sta qui perché le altre due gambe di O-19 — il consenso e il
    #   registro delle aperture — vivono già nel cruscotto, e la durata era
    #   l'unica che nessuna pagina poteva scrivere.
    #
    # La prova resta stretta: **un elenco esatto, non un permesso generico.**
    # Una quarta scrittura — cancellare un evento, chiudere un allarme,
    # eliminare un'immagine — la ferma ancora.
    assert scritture == ["/api/v1/vista/comandi",
                         "/api/v1/vista/comandi/ferma",
                         "/api/v1/vista/conservazione"], scritture
    assert len(router.routes) == 14, [r.path for r in router.routes]


def test_le_letture_restano_sole_letture(piattaforma):
    """
    La controprova dal di fuori, che non dipende dalla versione di FastAPI: se
    qualcuno rendesse scrivibile un indirizzo di lettura, questo smetterebbe di
    rispondere 405.
    """
    for percorso in ("/api/v1/vista/dispositivi", "/api/v1/vista/eventi",
                     "/api/v1/vista/immagini", "/api/v1/vista/procedure"):
        r = piattaforma["client"].post(percorso, headers=piattaforma["cliente"])
        assert r.status_code == 405, percorso


# ── P2: lo stato del flusso, tre fatti distinti ────────────────────────────

MANIFEST_TELECAMERA = {
    "capabilities": [{"name": "start_detection"}, {"name": "capture_image"}],
    "state": [{"name": "detection_active"}, {"name": "fotogrammi"},
              {"name": "flusso_fermo_da_s"}],
    "events": [], "context": {"locations": ["stanza paziente"]},
}


def _flusso(stato, eta=5.0, manifest=None):
    from app.vista import _flusso as calcola
    return calcola(manifest or MANIFEST_TELECAMERA, stato, eta)


def test_il_robot_dichiara_di_non_avere_un_flusso(piattaforma):
    """
    **Un campo che risponde sempre «spento» è indistinguibile da un guasto.**
    Il robot di fotogrammi non parla: la domanda non si applica, e si dice.
    """
    f = _flusso({}, manifest={"capabilities": [{"name": "goto_location"}]})
    assert f["configurato"] is False
    assert f["sintesi"] == "non_so"
    assert f["produce"] is None, "«non si applica» non è «non produce»"


def test_coperta_e_muta_non_e_coperta_e_tranquilla(piattaforma):
    """
    **Il guasto che somiglia alla quiete**: acceso, raggiungibile, e non arriva
    niente. È successo davvero, con una telecamera puntata contro il sole.
    """
    f = _flusso({"detection_active": True, "fotogrammi": 0, "flusso_fermo_da_s": 120})
    assert f["sintesi"] == "muto"
    assert f["produce"] is False
    assert "120" in f["perche"]

    viva = _flusso({"detection_active": True, "fotogrammi": 148, "flusso_fermo_da_s": 2.3})
    assert viva["sintesi"] == "produce"
    assert viva["produce"] is True


def test_flusso_fermo_da_s_non_significa_fermo(piattaforma):
    """
    ⚠️ **È una misura, non una bandiera.** La OAK-D manda `flusso_fermo_da_s` a
    ogni battito: è il tempo dall'ultima rilevazione, e 2 secondi vuol dire che
    sta benissimo. Leggere la presenza del campo come «fermo» — la lettura
    istintiva — la faceva risultare guasta a ogni battito.
    """
    sana = _flusso({"detection_active": True, "fotogrammi": 9, "flusso_fermo_da_s": 2.1})
    assert sana["sintesi"] == "produce", "2 secondi non sono un guasto"

    rotta = _flusso({"detection_active": True, "fotogrammi": 9, "flusso_fermo_da_s": 60})
    assert rotta["sintesi"] == "muto"


def test_spento_non_e_guasto(piattaforma):
    """Una telecamera spenta è una scelta, non un difetto: è giusto che taccia."""
    f = _flusso({"detection_active": False})
    assert f["sintesi"] == "spento"
    assert f["produce"] is False
    assert f["raggiungibile"] is True


def test_irraggiungibile_non_dice_che_non_produce(piattaforma):
    """
    `None` e non `False`: un dispositivo che non parla non *sta* producendo
    fotogrammi, ma dire di no affermerebbe una misura che nessuno ha fatto.
    """
    f = _flusso({"detection_active": True, "fotogrammi": 30}, eta=4000.0)
    assert f["raggiungibile"] is False
    assert f["produce"] is None
    assert f["sintesi"] == "non_so"

    mai = _flusso({}, eta=None)
    assert mai["produce"] is None and "mai" in mai["perche"]


def test_vivo_ma_senza_stato_non_si_inventa(piattaforma):
    """Lo stato vive in memoria: dopo un riavvio è vuoto per una ventina di secondi."""
    f = _flusso({})
    assert f["sintesi"] == "non_so"
    assert f["produce"] is None


def test_i_tre_fatti_arrivano_nella_risposta(piattaforma):
    store = piattaforma["store"]
    store.salva_manifest("temi-prova", MANIFEST_TELECAMERA)
    piattaforma["client"].post(
        "/api/v1/battito",
        json={"device_id": "temi-prova",
              "state": {"detection_active": True, "fotogrammi": 42}},
        headers=piattaforma["dispositivo"],
    )
    d = piattaforma["client"].get(
        "/api/v1/vista/dispositivi", headers=piattaforma["cliente"]
    ).json()["dispositivi"][0]

    assert set(d["flusso"]) >= {"configurato", "raggiungibile", "produce",
                                "sintesi", "perche"}
    assert d["flusso"]["produce"] is True
    assert d["flusso"]["fotogrammi_ultimo_battito"] == 42


# ── P3: comandare come chiamata ────────────────────────────────────────────

def _procedura(piattaforma, nome="Vai in farmacia"):
    return piattaforma["store"].salva_piano(
        nome, "per la demo", [{"name": "goto_location",
                               "arguments": {"location": "farmacia"}}]
    )


def _vivo(piattaforma):
    """Un battito, perché il dispositivo risulti collegato adesso."""
    piattaforma["client"].post(
        "/api/v1/battito", json={"device_id": "temi-prova"},
        headers=piattaforma["dispositivo"],
    )


def test_un_ordine_torna_con_un_identificativo_da_seguire(piattaforma):
    _procedura(piattaforma)
    _vivo(piattaforma)

    r = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["cliente"],
        json={"device_id": "temi-prova", "procedura": "Vai in farmacia"},
    )
    assert r.status_code == 201, r.text
    c = r.json()["comando"]
    assert c["id"] and c["procedura"] == "Vai in farmacia"
    assert c["chiesto_da"] == "prova", "si registra chi l'ha chiesto"
    assert c["stato"] == "in attesa che il dispositivo lo prenda"

    seguito = piattaforma["client"].get(
        f"/api/v1/vista/comandi/{c['id']}", headers=piattaforma["cliente"]
    ).json()["comando"]
    assert seguito["id"] == c["id"]


def test_un_dispositivo_spento_rifiuta_subito_e_dice_perche(piattaforma):
    """
    **Il cuore di P3.** Mettere in coda un ordine per un dispositivo spento e
    rispondere «va bene» fa aspettare qualcuno davanti a un robot che non si
    muoverà: la coda vive in memoria e lui non la verrà mai a prendere.
    """
    _procedura(piattaforma)
    # nessun battito: il dispositivo non ha mai parlato

    r = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["cliente"],
        json={"device_id": "temi-prova", "procedura": "Vai in farmacia"},
    )
    assert r.status_code == 409
    assert "non ha mai parlato" in r.json()["detail"]
    assert piattaforma["store"].comandi() == [], "non si registra un ordine rifiutato"


def test_una_procedura_sconosciuta_dice_quali_ci_sono(piattaforma):
    """Un nome sbagliato è quasi sempre un nome cambiato."""
    _procedura(piattaforma, "Vai in farmacia")
    _vivo(piattaforma)

    r = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["cliente"],
        json={"device_id": "temi-prova", "procedura": "Vai in cucina"},
    )
    assert r.status_code == 404
    assert "Vai in farmacia" in r.json()["detail"]


def test_un_dispositivo_sconosciuto_non_si_comanda(piattaforma):
    _procedura(piattaforma)
    r = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["cliente"],
        json={"device_id": "non-esiste", "procedura": "Vai in farmacia"},
    )
    assert r.status_code == 404


def test_senza_chiave_non_si_comanda(piattaforma):
    _procedura(piattaforma)
    _vivo(piattaforma)
    r = piattaforma["client"].post(
        "/api/v1/vista/comandi",
        json={"device_id": "temi-prova", "procedura": "Vai in farmacia"},
    )
    assert r.status_code == 401


def test_la_chiave_di_un_dispositivo_non_comanda(piattaforma):
    """Un robot non deve poter ordinare a un altro robot."""
    _procedura(piattaforma)
    _vivo(piattaforma)
    r = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["dispositivo"],
        json={"device_id": "temi-prova", "procedura": "Vai in farmacia"},
    )
    assert r.status_code == 401


def test_chiesto_consegnato_e_concluso_sono_tre_istanti(piattaforma):
    """
    Fra consegna e conclusione c'è il viaggio del robot, ed è lì che chi ha
    dato l'ordine si chiede se deve alzarsi. Un «fatto sì/no» lo nasconde.
    """
    _procedura(piattaforma)
    _vivo(piattaforma)
    id_comando = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["cliente"],
        json={"device_id": "temi-prova", "procedura": "Vai in farmacia"},
    ).json()["comando"]["id"]

    def stato():
        return piattaforma["client"].get(
            f"/api/v1/vista/comandi/{id_comando}", headers=piattaforma["cliente"]
        ).json()["comando"]

    assert stato()["consegnato"]["istante"] is None

    # il battito successivo glielo consegna
    _vivo(piattaforma)
    preso = stato()
    assert preso["consegnato"]["istante"] is not None, "consegnato"
    assert preso["concluso"]["istante"] is None, "ma non ancora concluso"
    assert preso["stato"] == "in corso"

    piattaforma["store"].segna_comando_concluso(id_comando, "eseguito")
    finito = stato()
    assert finito["stato"] == "concluso" and finito["esito"] == "eseguito"


def test_le_procedure_si_possono_elencare(piattaforma):
    _procedura(piattaforma, "Vai in farmacia")
    _procedura(piattaforma, "Fotografa la stanza")
    nomi = [p["nome"] for p in piattaforma["client"].get(
        "/api/v1/vista/procedure", headers=piattaforma["cliente"]
    ).json()["procedure"]]
    assert set(nomi) == {"Vai in farmacia", "Fotografa la stanza"}


# ── O-19: la conservazione delle immagini ──────────────────────────────────

def _vecchia(piattaforma, giorni_fa: float) -> int:
    """Una fotografia con la data spostata indietro, per provare la scadenza."""
    id_img = piattaforma["store"].salva_immagine(
        device_id="temi-prova", jpeg=b"\xff\xd8\xff\xd9",
        larghezza=8, altezza=8, action_id=None,
    )
    quando = (datetime.now(timezone.utc) - timedelta(days=giorni_fa)).isoformat()
    with piattaforma["store"].connessione() as conn:
        conn.execute("UPDATE images SET at = ? WHERE id = ?", (quando, id_img))
    return id_img


def test_per_difetto_non_si_cancella_niente(piattaforma):
    """
    **Zero vuol dire per sempre.** Cancellare le immagini di una struttura è
    una decisione che qualcuno deve prendere: una durata predefinita non è
    decisa da nessuno, e O-19 la vuole «decisa prima».
    """
    store = piattaforma["store"]
    _vecchia(piattaforma, 3650)
    assert store.giorni_di_conservazione() == 0
    assert store.pulisci_immagini() == 0
    assert store.conta_immagini() == 1


def test_oltre_la_scadenza_le_immagini_spariscono(piattaforma):
    store = piattaforma["store"]
    store.scrivi_impostazione(store.CHIAVE_CONSERVAZIONE, "30")

    vecchia = _vecchia(piattaforma, 40)
    recente = _vecchia(piattaforma, 3)

    assert store.pulisci_immagini() == 1
    assert store.immagine(vecchia) is None
    assert store.immagine(recente) is not None


def test_una_durata_illeggibile_non_cancella(piattaforma):
    """
    Il caso in cui qualcuno scrive «trenta» invece di «30». La risposta
    prudente è tenerle: una pulizia che parte su un valore che non si capisce
    cancella cose vere.
    """
    store = piattaforma["store"]
    store.scrivi_impostazione(store.CHIAVE_CONSERVAZIONE, "trenta")
    _vecchia(piattaforma, 400)
    assert store.giorni_di_conservazione() == 0
    assert store.pulisci_immagini() == 0


def test_la_politica_si_legge_dalla_porta(piattaforma):
    store = piattaforma["store"]
    store.scrivi_impostazione(store.CHIAVE_CONSERVAZIONE, "30")
    _vecchia(piattaforma, 40)

    c = piattaforma["client"].get(
        "/api/v1/vista/conservazione", headers=piattaforma["cliente"]
    ).json()["conservazione"]
    assert c["giorni"] == 30 and c["cancella_da_sola"] is True
    assert c["quante_scadute_adesso"] == 1


def test_senza_scadenza_la_porta_lo_dice(piattaforma):
    """Un archivio che non scade è una scelta, e va scritta sullo schermo."""
    c = piattaforma["client"].get(
        "/api/v1/vista/conservazione", headers=piattaforma["cliente"]
    ).json()["conservazione"]
    assert c["giorni"] == 0 and c["cancella_da_sola"] is False


# ── togliere un dispositivo ────────────────────────────────────────────────

def test_si_dice_quanto_sta_per_sparire(piattaforma):
    """
    «Togli il dispositivo di prova» e se ne vanno cinquecento eventi di un
    altro: una cancellazione che non lo dichiara si fa per sbaglio.
    """
    store = piattaforma["store"]
    store.registra_evento("temi-prova", "person_detected", {"persone": 1})
    store.registra_evento("temi-prova", "person_lost", None)
    store.salva_immagine(device_id="temi-prova", jpeg=b"\xff\xd8\xff\xd9",
                         larghezza=8, altezza=8, action_id=None)
    store.scrivi_mappa("temi-prova", _mappa_finta())

    conti = store.cosa_sparirebbe("temi-prova")
    assert conti["events"] == 2 and conti["images"] == 1 and conti["mappe"] == 1


def test_eliminare_porta_via_anche_i_file(piattaforma):
    """
    **Prima i file, poi le righe.** Al contrario resterebbero righe che
    puntano a file spariti, e ci si accorge solo quando qualcuno prova ad
    aprirli.
    """
    store = piattaforma["store"]
    id_img = store.salva_immagine(device_id="temi-prova", jpeg=b"\xff\xd8\xff\xd9",
                                  larghezza=8, altezza=8, action_id=None)
    percorso = store.CARTELLA_IMMAGINI / store.immagine(id_img)["file"]
    assert percorso.is_file()

    store.elimina_dispositivo("temi-prova")
    assert not percorso.exists(), "il file se n'è andato"
    assert store.dispositivo("temi-prova") is None
    assert store.immagine(id_img) is None


def test_se_ne_vanno_anche_le_regole_che_lo_nominano(piattaforma):
    """
    Una regola che punta a un dispositivo che non c'è più resta lì a scattare
    a vuoto.
    """
    store = piattaforma["store"]
    plan_id = store.salva_piano("Un piano", "", [{"name": "goto_home", "arguments": {}}])
    store.salva_regola({
        "nome": "prova", "tipo": "evento", "da_device": "temi-prova",
        "evento": "person_detected", "ora_da": None, "ora_a": None,
        "pausa_minuti": 10, "plan_id": plan_id, "su_device": "temi-prova",
    })
    assert store.cosa_sparirebbe("temi-prova")["regole"] == 1

    store.elimina_dispositivo("temi-prova")
    assert store.regole() == []


def test_lo_stato_in_memoria_se_ne_va_con_il_resto(piattaforma):
    """Altrimenti resterebbe «vivo» fino al prossimo riavvio."""
    store = piattaforma["store"]
    piattaforma["client"].post(
        "/api/v1/battito", json={"device_id": "temi-prova", "location": "farmacia"},
        headers=piattaforma["dispositivo"],
    )
    assert store.stato_corrente("temi-prova")

    store.elimina_dispositivo("temi-prova")
    assert store.stato_corrente("temi-prova") == {}
    assert store.stato_detto_il("temi-prova") is None


def _tecnico(piattaforma):
    """
    Un amministratore **del database di prova**, per esercitare le pagine
    tecniche. Esistono solo dentro questa prova e muoiono con la cartella
    temporanea.
    """
    piattaforma["store"].crea_admin("prova", "password-di-prova")
    piattaforma["client"].post(
        "/login", data={"username": "prova", "password": "password-di-prova"}
    )


def test_senza_il_nome_esatto_non_si_elimina(piattaforma):
    """
    **La prova che conta.** Un pulsante «elimina» accanto a «revoca chiave» si
    preme per sbaglio, e qui non c'è un cestino da cui ripescare: riscrivere
    l'identificativo costa cinque secondi, e li costa solo a chi sta
    cancellando.
    """
    _tecnico(piattaforma)
    piattaforma["store"].registra_evento("temi-prova", "person_detected", None)

    # Maiuscole diverse = identificativo diverso: i device_id distinguono.
    # Gli spazi intorno no, e di proposito — vedi la rotta.
    for sbagliata in ("", "temi", "TEMI-PROVA", "temi-prova2"):
        piattaforma["client"].post(
            "/dispositivi/temi-prova/elimina", data={"conferma": sbagliata}
        )
        assert piattaforma["store"].dispositivo("temi-prova") is not None, sbagliata

    # Gli spazi di un copia-incolla non sono un ostacolo che vale la pena
    # mettere: chi li ha intorno ha comunque riscritto l'identificativo.
    piattaforma["client"].post(
        "/dispositivi/temi-prova/elimina", data={"conferma": " temi-prova "}
    )
    assert piattaforma["store"].dispositivo("temi-prova") is None


def test_senza_essere_entrati_non_si_elimina(piattaforma):
    """La pagina sta dietro il cookie tecnico, e anche l'azione."""
    piattaforma["client"].post(
        "/dispositivi/temi-prova/elimina", data={"conferma": "temi-prova"}
    )
    assert piattaforma["store"].dispositivo("temi-prova") is not None


# ── chi sa fare cosa, e il no che arriva in tempo ──────────────────────────
#
# Il 12 novembre 2026 O.C.I.O. mandava ogni procedura al primo robot, perché
# questa porta non diceva chi la sapesse eseguire e un cruscotto non aveva
# altro da cui dedurlo. «Tara Pavimento» è finita al robot due volte: accettata
# due volte, e rimasta in coda per sempre — la coda vive in memoria e il robot
# non viene a prendersi un piano che non sa eseguire.

def _procedura_da_telecamera(piattaforma, nome="Tara Pavimento"):
    return piattaforma["store"].salva_piano(
        nome, "solo la telecamera", [{"name": "tara_pavimento", "arguments": {}}]
    )


def test_ogni_procedura_dice_chi_la_sa_eseguire(piattaforma):
    _procedura(piattaforma)
    _vivo(piattaforma)

    r = piattaforma["client"].get(
        "/api/v1/vista/procedure", headers=piattaforma["cliente"]
    )
    p = next(x for x in r.json()["procedure"] if x["nome"] == "Vai in farmacia")
    assert p["serve_un_dispositivo"] is True
    assert [e["device_id"] for e in p["esecutori"]] == ["temi-prova"]
    assert p["esecutori"][0]["raggiungibile"] is True


def test_chi_non_la_sa_fare_non_compare_fra_gli_esecutori(piattaforma):
    _procedura_da_telecamera(piattaforma)
    _vivo(piattaforma)

    r = piattaforma["client"].get(
        "/api/v1/vista/procedure", headers=piattaforma["cliente"]
    )
    p = next(x for x in r.json()["procedure"] if x["nome"] == "Tara Pavimento")
    assert p["esecutori"] == []
    assert p["capacita_mancanti"] == ["tara_pavimento"], "si dice cosa manca"


def test_si_dice_cosa_manca_a_chi_ci_va_piu_vicino(piattaforma):
    """
    Non tutto il fabbisogno del piano. Il 12 novembre 2026 il cruscotto ha
    scritto che per «Consegna farmaci» mancavano quattro capacità: tre il robot
    le sapeva fare, e il messaggio faceva sembrare rotto tutto l'impianto
    mentre a mancare era una cassettiera sola.
    """
    piattaforma["store"].salva_piano("Consegna farmaci", "", [
        {"name": "goto_location", "arguments": {"location": "farmacia"}},
        {"name": "apri_cassetto", "arguments": {"numero": 1}},
    ])
    _vivo(piattaforma)

    r = piattaforma["client"].get(
        "/api/v1/vista/procedure", headers=piattaforma["cliente"]
    )
    p = next(x for x in r.json()["procedure"] if x["nome"] == "Consegna farmaci")
    assert p["esecutori"] == []
    assert p["capacita_mancanti"] == ["apri_cassetto"], (
        "goto_location il robot la sa fare: non va elencata fra quelle che mancano"
    )


def test_un_dispositivo_zitto_e_un_esecutore_non_raggiungibile(piattaforma):
    """
    Un elenco che offre quello che la porta accanto rifiuterebbe è un elenco
    che mente: si usa la stessa soglia di `POST /comandi`.
    """
    _procedura(piattaforma)
    # nessun battito

    r = piattaforma["client"].get(
        "/api/v1/vista/procedure", headers=piattaforma["cliente"]
    )
    p = next(x for x in r.json()["procedure"] if x["nome"] == "Vai in farmacia")
    assert [e["raggiungibile"] for e in p["esecutori"]] == [False]


def test_una_procedura_della_piattaforma_non_appartiene_a_nessuno(piattaforma):
    """
    Un piano che non chiede niente a nessun dispositivo lo «saprebbero fare»
    tutti. Vero e inutile: non appartiene a nessuno di loro, e dirlo con un
    elenco pieno manderebbe un cruscotto a mostrarlo sotto ognuno.
    """
    piattaforma["store"].salva_piano("Riassunto della notte", "", [])
    _vivo(piattaforma)

    r = piattaforma["client"].get(
        "/api/v1/vista/procedure", headers=piattaforma["cliente"]
    )
    p = next(x for x in r.json()["procedure"] if x["nome"] == "Riassunto della notte")
    assert p["serve_un_dispositivo"] is False
    assert p["esecutori"] == []


def test_un_ordine_che_il_dispositivo_non_sa_eseguire_e_rifiutato_subito(piattaforma):
    """
    **Il difetto del 12 novembre 2026.** Prima questa chiamata rispondeva 201 e
    la riga restava aperta per sempre.
    """
    _procedura_da_telecamera(piattaforma)
    _vivo(piattaforma)

    r = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["cliente"],
        json={"device_id": "temi-prova", "procedura": "Tara Pavimento"},
    )
    assert r.status_code == 409
    assert "non può eseguire" in r.json()["detail"]
    assert "tara_pavimento" in r.json()["detail"], "si dice cosa non sa fare"
    assert piattaforma["store"].comandi() == [], "non si registra un ordine rifiutato"


def test_spento_batte_incapace_nel_messaggio(piattaforma):
    """
    Quando sono vere tutte e due, «non è collegato» è più utile di «non sa
    farlo»: la prima si rimedia accendendolo.
    """
    _procedura_da_telecamera(piattaforma)
    # nessun battito

    r = piattaforma["client"].post(
        "/api/v1/vista/comandi", headers=piattaforma["cliente"],
        json={"device_id": "temi-prova", "procedura": "Tara Pavimento"},
    )
    assert r.status_code == 409
    assert "non ha mai parlato" in r.json()["detail"]
