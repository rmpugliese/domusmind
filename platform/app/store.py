"""
Persistenza: SQLite, senza ORM.

Una casa, un paio di dispositivi. `sqlite3` è nella libreria standard, il
database è un file che si può aprire e guardare, e le query sono SQL leggibile.
Un ORM qui aggiungerebbe una dipendenza e uno strato da spiegare, senza
risolvere nessun problema che abbiamo.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Sequence

log = logging.getLogger("domusmind.store")

DB_PATH = Path(__file__).resolve().parent.parent / "domusmind.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    device_id     TEXT PRIMARY KEY,
    kind          TEXT NOT NULL,
    name          TEXT,
    api_key       TEXT NOT NULL,
    manifest      TEXT,
    paired_at     TEXT NOT NULL,
    last_seen_at  TEXT,
    last_seen_ip  TEXT
);

CREATE TABLE IF NOT EXISTS rules (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    at             TEXT NOT NULL,
    nome           TEXT NOT NULL,
    -- innesco
    tipo           TEXT NOT NULL,      -- 'evento' | 'immagine'
    da_device      TEXT,               -- NULL = da qualunque dispositivo
    evento         TEXT,               -- solo per tipo 'evento'
    -- quando vale
    ora_da         TEXT,               -- "HH:MM", NULL = sempre
    ora_a          TEXT,
    pausa_minuti   INTEGER NOT NULL DEFAULT 10,
    attiva         INTEGER NOT NULL DEFAULT 1,
    -- azione
    plan_id        INTEGER NOT NULL REFERENCES plans(id),
    su_device      TEXT NOT NULL,
    -- storia
    ultimo_scatto  TEXT
);

CREATE TABLE IF NOT EXISTS settings (
    chiave  TEXT PRIMARY KEY,
    valore  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS emails (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    at           TEXT NOT NULL,
    destinatari  TEXT NOT NULL,
    con_foto     INTEGER NOT NULL
);

-- Un ordine chiesto da un'applicazione cliente (§8.5).
--
-- **Ha una riga sua, mentre «esegui adesso» dall'amministrazione non ce
-- l'ha**, e la differenza è il motivo per cui P3 esiste: chi preme un pulsante
-- sta guardando lo schermo e vede se il robot si muove, chi chiama per rete
-- no. Senza un identificativo seguibile, «ho mandato il robot in farmacia»
-- resta un'affermazione che nessuno può verificare.
CREATE TABLE IF NOT EXISTS comandi (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id     TEXT NOT NULL,
    plan_id       INTEGER NOT NULL REFERENCES plans(id),
    procedura     TEXT NOT NULL,     -- il nome, copiato: i piani si rinominano
    chiesto_da    TEXT NOT NULL,     -- quale cliente
    chiesto_il    TEXT NOT NULL,
    consegnato_il TEXT,              -- quando il dispositivo se l'è preso
    concluso_il   TEXT,
    esito         TEXT
);

CREATE TABLE IF NOT EXISTS clienti (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    nome       TEXT NOT NULL,
    api_key    TEXT NOT NULL UNIQUE,
    creato_il  TEXT NOT NULL,
    revocato   INTEGER NOT NULL DEFAULT 0,
    visto_la   TEXT
);

CREATE TABLE IF NOT EXISTS mappe (
    device_id  TEXT PRIMARY KEY,
    at         TEXT NOT NULL,
    dati       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    device_id  TEXT NOT NULL,
    tipo       TEXT NOT NULL,
    dati       TEXT               -- JSON, quello che il dispositivo ha ritenuto utile
);

CREATE TABLE IF NOT EXISTS plans (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    nome        TEXT NOT NULL UNIQUE,
    descrizione TEXT,
    passi       TEXT NOT NULL          -- JSON: [{"name": ..., "arguments": {...}}]
);

CREATE TABLE IF NOT EXISTS tasks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    plan_id     INTEGER NOT NULL REFERENCES plans(id),
    device_id   TEXT NOT NULL,
    ora         TEXT NOT NULL,         -- "HH:MM", ora locale
    giorni      TEXT NOT NULL,         -- "1234567" (lun-dom) oppure sottoinsieme
    attivo      INTEGER NOT NULL DEFAULT 1,
    -- Stato di consegna. `preso_il` è la prenotazione: serve a non consegnare
    -- due volte lo stesso compito a due battiti ravvicinati.
    eseguito_il TEXT,
    preso_il    TEXT,
    esito       TEXT
);

-- Quello che il sistema sa e che nessun modello può ricordare.
--
-- Due ambiti indipendenti, e la differenza conta: `device_id` è **chi**,
-- `dove` è **dove**. Una nota può valere per il temi in tutta la casa, o per
-- chiunque ma solo in cucina. Entrambi NULL = vale sempre, per tutti, che è il
-- caso normale.
CREATE TABLE IF NOT EXISTS knowledge (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    at         TEXT NOT NULL,
    device_id  TEXT,              -- NULL = vale per tutta la casa
    dove       TEXT,              -- NULL = vale in ogni luogo
    titolo     TEXT NOT NULL,
    testo      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pairing_codes (
    code        TEXT PRIMARY KEY,
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE TABLE IF NOT EXISTS admin (
    username    TEXT PRIMARY KEY,
    salt        TEXT NOT NULL,
    hash        TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

-- I contenuti multimediali che il robot può riprodurre.
--
-- **Un contenuto ha o un file o un collegamento, mai tutti e due.** Caricato,
-- il file sta in `contenuti/` e la piattaforma lo serve; collegato, l'indirizzo
-- punta altrove — un NAS di casa, un web server — e la piattaforma non lo
-- scarica nemmeno per guardarlo. Sono due modi di dire dove sta una cosa, e
-- tenerli in due colonne separate fa sì che «dove sta» resti sempre una domanda
-- con una risposta sola.
--
-- I nomi sono unici perché è con il nome che li si chiede a voce, ed è il nome
-- che finisce in un piano scritto a mano.
CREATE TABLE IF NOT EXISTS media (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    at       TEXT NOT NULL,
    nome     TEXT NOT NULL UNIQUE,
    tipo     TEXT NOT NULL,        -- video | immagine | audio
    dove     TEXT,                 -- NULL = si può mostrare ovunque
    url      TEXT,                 -- collegamento esterno, oppure NULL
    file     TEXT,                 -- file in contenuti/, oppure NULL
    bytes    INTEGER,
    secondi  INTEGER,              -- quanto resta in scena: solo le immagini
    continuo INTEGER NOT NULL DEFAULT 0  -- 1 = flusso senza fine (una radio)
);
-- `continuo` non dice «è lungo»: dice che **non finisce**, e la differenza non
-- è di grado ma di natura.
--
-- Un video è un'azione: comincia, dura, finisce, e il passo di piano che l'ha
-- chiesto finisce con lui. Una radio è uno stato, come una lampada accesa:
-- `play_media` ha successo nell'istante in cui parte, e si spegne solo quando
-- qualcuno dice di spegnerla.
--
-- Trattare il secondo come il primo è il difetto che questa colonna toglie: il
-- robot aspettava la fine di tutto, e dopo otto minuti dichiarava fallimento e
-- spegneva. Una radio moriva ogni otto minuti senza che nessuno l'avesse
-- chiesto.

-- Le fotografie scattate dai dispositivi.
--
-- Nel database stanno i metadati; il JPEG sta su disco, in `immagini/`.
-- Tenere binari dentro SQLite renderebbe il file impossibile da guardare e da
-- copiare, e non risolverebbe niente.
CREATE TABLE IF NOT EXISTS images (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    device_id   TEXT NOT NULL,
    file        TEXT NOT NULL,
    bytes       INTEGER NOT NULL,
    width       INTEGER,
    height      INTEGER,
    action_id   TEXT
);

-- Cosa è stato detto al robot e cosa ha risposto.
--
-- Non è un registro tecnico: è la domanda "cosa ha fatto oggi" posta da chi si
-- fida del sistema per assistere una persona. In fase 2, quando il robot agirà
-- anche di propria iniziativa, sarà l'unico modo per rispondere.
CREATE TABLE IF NOT EXISTS interactions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    device_id   TEXT NOT NULL,
    utterance   TEXT,
    say         TEXT,
    action      TEXT,
    scartata    TEXT
);
"""

"""
Quanto vale un codice di accoppiamento: **ventiquattro ore**.

Erano trenta giorni, e la ragione scritta qui era sbagliata — non nei fatti, ma
nel nesso. Diceva: una finestra stretta garantisce che il giorno in cui serve
sia scaduta. Vero della **prima** versione, che durava quindici minuti *e si
rigenerava a ogni avvio della piattaforma*: chi si era annotato il codice se lo
ritrovava morto senza aver fatto niente, e il primo accoppiamento vero fallì
così.

Ma la correzione furono due cose insieme — smettere di rigenerare, e allungare
a trenta giorni — e **solo la prima era necessaria**. Oggi
`codice_pairing_valido()` riusa quello già emesso finché è buono, quindi una
finestra breve non ha più l'effetto che aveva causato il guasto. Ventiquattro
ore coprono il flusso vero, che è: leggi il codice dall'amministrazione, vai dal
robot, lo digiti. E se scade c'è il pulsante che ne emette un altro.

Cosa protegge davvero: il codice è di **sei cifre** e vale **una volta sola**,
ma chi lo indovina ottiene una API key valida — cioè un dispositivo legittimo
sulla piattaforma. Un milione di combinazioni provate a raffica si esauriscono
in minuti, quindi la scadenza da sola non basta: vedi il limite ai tentativi in
`devices.py`, che è la difesa che conta.
"""
DURATA_CODICE = timedelta(hours=float(os.environ.get("DOMUSMIND_PAIRING_HOURS", "24")))

# Quante interazioni conservare. Una casa, non un archivio.
INTERAZIONI_CONSERVATE = 500

# Quante fotografie tenere per dispositivo. Un archivio che cresce senza limite
# in casa di qualcuno non è una funzione: è un rischio.
IMMAGINI_CONSERVATE = 200


def adesso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connessione() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def inizializza() -> None:
    with connessione() as conn:
        conn.executescript(SCHEMA)
        # `CREATE TABLE IF NOT EXISTS` non aggiunge colonne a una tabella che
        # c'è già: su un impianto in funzione lo schema qui sopra è quello
        # nuovo e il database quello vecchio, e la differenza si scopre alla
        # prima query. Le colonne aggiunte dopo vanno elencate qui.
        _aggiungi_colonna(conn, "knowledge", "dove", "TEXT")
        _aggiungi_colonna(conn, "media", "dove", "TEXT")
        _aggiungi_colonna(conn, "media", "continuo", "INTEGER NOT NULL DEFAULT 0")


def _aggiungi_colonna(conn: sqlite3.Connection, tabella: str,
                      colonna: str, tipo: str) -> None:
    esistenti = {r[1] for r in conn.execute(f"PRAGMA table_info({tabella})")}
    if not esistenti or colonna in esistenti:
        return
    conn.execute(f"ALTER TABLE {tabella} ADD COLUMN {colonna} {tipo}")
    log.info("Database: aggiunta la colonna %s.%s", tabella, colonna)


# ── codici di accoppiamento ────────────────────────────────────────────────

def genera_codice_pairing() -> tuple[str, str]:
    """Sei cifre. Restituisce (codice, scadenza)."""
    codice = f"{secrets.randbelow(1_000_000):06d}"
    scadenza = (datetime.now(timezone.utc) + DURATA_CODICE).isoformat()
    with connessione() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO pairing_codes (code, expires_at, used_at) VALUES (?, ?, NULL)",
            (codice, scadenza),
        )
    return codice, scadenza


def codice_pairing_valido() -> tuple[str, str]:
    """
    Il codice da mostrare all'utente: riusa quello già emesso se è ancora buono,
    altrimenti ne emette uno nuovo.

    Rigenerarlo a ogni avvio della piattaforma sembra prudente e invece è solo
    fastidioso: chi ha annotato il codice se lo ritrova scaduto senza motivo,
    e in sviluppo — dove il server si riavvia di continuo — rende
    l'accoppiamento una lotteria. È già successo.
    """
    with connessione() as conn:
        riga = conn.execute(
            "SELECT code, expires_at FROM pairing_codes WHERE used_at IS NULL "
            "ORDER BY expires_at DESC LIMIT 1"
        ).fetchone()

    if riga and datetime.fromisoformat(riga["expires_at"]) > datetime.now(timezone.utc):
        return riga["code"], riga["expires_at"]

    return genera_codice_pairing()


def consuma_codice_pairing(codice: str) -> bool:
    """Verifica e marca come usato. Un codice vale una volta sola."""
    with connessione() as conn:
        riga = conn.execute(
            "SELECT expires_at, used_at FROM pairing_codes WHERE code = ?", (codice,)
        ).fetchone()

        if riga is None or riga["used_at"] is not None:
            return False
        if datetime.fromisoformat(riga["expires_at"]) < datetime.now(timezone.utc):
            return False

        conn.execute("UPDATE pairing_codes SET used_at = ? WHERE code = ?", (adesso(), codice))
        return True


# ── dispositivi ────────────────────────────────────────────────────────────

def registra_dispositivo(device_id: str, kind: str, name: str | None) -> str:
    """
    Registra il dispositivo e restituisce una API key nuova.

    Ri-accoppiare un dispositivo già noto **non ne crea uno nuovo**: aggiorna la
    chiave e conserva `device_id` e manifest. È il comportamento previsto da §5:
    revocare e riaccoppiare non deve far perdere l'identità del robot.
    """
    api_key = secrets.token_urlsafe(32)
    with connessione() as conn:
        conn.execute(
            """
            INSERT INTO devices (device_id, kind, name, api_key, paired_at)
                 VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(device_id) DO UPDATE SET
                 kind = excluded.kind,
                 name = excluded.name,
                 api_key = excluded.api_key
            """,
            (device_id, kind, name, api_key, adesso()),
        )
    return api_key


def dispositivo_per_api_key(api_key: str) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute("SELECT * FROM devices WHERE api_key = ?", (api_key,)).fetchone()
    return dict(riga) if riga else None


def dispositivo(device_id: str) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute("SELECT * FROM devices WHERE device_id = ?", (device_id,)).fetchone()
    return dict(riga) if riga else None


def elenco_dispositivi() -> list[dict[str, Any]]:
    with connessione() as conn:
        righe = conn.execute("SELECT * FROM devices ORDER BY paired_at").fetchall()
    return [dict(r) for r in righe]


def salva_manifest(device_id: str, manifest: dict[str, Any]) -> None:
    with connessione() as conn:
        conn.execute(
            "UPDATE devices SET manifest = ? WHERE device_id = ?",
            (json.dumps(manifest, ensure_ascii=False), device_id),
        )


def leggi_manifest(device_id: str) -> dict[str, Any] | None:
    riga = dispositivo(device_id)
    if not riga or not riga.get("manifest"):
        return None
    return json.loads(riga["manifest"])


# ── amministratore ─────────────────────────────────────────────────────────

def _impronta(password: str, salt: str) -> str:
    """
    PBKDF2 dalla libreria standard, 200.000 iterazioni.

    Niente dipendenze: una password in chiaro nel database sarebbe indifendibile
    anche in casa, ma per proteggerla non serve importare niente.
    """
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt), 200_000
    ).hex()


def esiste_admin() -> bool:
    with connessione() as conn:
        return conn.execute("SELECT COUNT(*) c FROM admin").fetchone()["c"] > 0


def crea_admin(username: str, password: str) -> None:
    salt = secrets.token_bytes(16).hex()
    with connessione() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO admin (username, salt, hash, created_at) VALUES (?, ?, ?, ?)",
            (username, salt, _impronta(password, salt), adesso()),
        )


def verifica_admin(username: str, password: str) -> bool:
    with connessione() as conn:
        riga = conn.execute("SELECT salt, hash FROM admin WHERE username = ?", (username,)).fetchone()
    if riga is None:
        return False
    # compare_digest e non ==: il confronto non deve rivelare nulla nei tempi.
    return secrets.compare_digest(_impronta(password, riga["salt"]), riga["hash"])


# ── interazioni ────────────────────────────────────────────────────────────

def registra_interazione(
    device_id: str,
    utterance: str | None,
    say: str | None,
    action: str | None,
    scartata: str | None = None,
) -> None:
    with connessione() as conn:
        conn.execute(
            "INSERT INTO interactions (at, device_id, utterance, say, action, scartata)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (adesso(), device_id, utterance, say, action, scartata),
        )
        # Una casa, non un data center: si conservano le ultime, non tutte.
        conn.execute(
            "DELETE FROM interactions WHERE id NOT IN"
            " (SELECT id FROM interactions ORDER BY id DESC LIMIT ?)",
            (INTERAZIONI_CONSERVATE,),
        )


def ultime_interazioni(quante: int = 40, device_id: str | None = None) -> list[dict[str, Any]]:
    with connessione() as conn:
        if device_id:
            righe = conn.execute(
                "SELECT * FROM interactions WHERE device_id = ? ORDER BY id DESC LIMIT ?",
                (device_id, quante),
            ).fetchall()
        else:
            righe = conn.execute(
                "SELECT * FROM interactions ORDER BY id DESC LIMIT ?", (quante,)
            ).fetchall()
    return [dict(r) for r in righe]


def conta_interazioni(device_id: str | None = None) -> int:
    with connessione() as conn:
        if device_id:
            riga = conn.execute(
                "SELECT COUNT(*) c FROM interactions WHERE device_id = ?", (device_id,)
            ).fetchone()
        else:
            riga = conn.execute("SELECT COUNT(*) c FROM interactions").fetchone()
    return riga["c"]


# ── regole ─────────────────────────────────────────────────────────────────

def salva_regola(dati: dict[str, Any]) -> int:
    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO rules (at, nome, tipo, da_device, evento, ora_da, ora_a,"
            " pausa_minuti, plan_id, su_device) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (adesso(), dati["nome"], dati["tipo"], dati.get("da_device"),
             dati.get("evento"), dati.get("ora_da"), dati.get("ora_a"),
             dati.get("pausa_minuti", 10), dati["plan_id"], dati["su_device"]),
        )
        return cursore.lastrowid


def regole() -> list[dict[str, Any]]:
    with connessione() as conn:
        righe = conn.execute(
            "SELECT r.*, p.nome AS piano_nome FROM rules r"
            " JOIN plans p ON p.id = r.plan_id ORDER BY r.id"
        ).fetchall()
    return [dict(r) for r in righe]


def elimina_regola(id_regola: int) -> bool:
    with connessione() as conn:
        return conn.execute("DELETE FROM rules WHERE id = ?", (id_regola,)).rowcount > 0


def commuta_regola(id_regola: int) -> None:
    with connessione() as conn:
        conn.execute("UPDATE rules SET attiva = 1 - attiva WHERE id = ?", (id_regola,))


def commuta_compito(id_compito: int) -> None:
    """
    Sospende o riattiva un compito programmato.

    **Esisteva già a metà**: `compiti.py` salta i compiti con `attivo = 0`, la
    colonna c'è dal primo giorno, e nessuno poteva scriverla — l'unico gesto
    offerto era cancellare. Chi voleva zittire per una settimana la sveglia
    delle medicine doveva buttare via l'orario, i giorni e il piano, e
    riscriverli a memoria dopo.

    È la stessa asimmetria che le regole non hanno: quelle si spengono e si
    riaccendono da sempre.
    """
    with connessione() as conn:
        conn.execute("UPDATE tasks SET attivo = 1 - attivo WHERE id = ?", (id_compito,))


def segna_scatto(id_regola: int, quando: str) -> None:
    with connessione() as conn:
        conn.execute("UPDATE rules SET ultimo_scatto = ? WHERE id = ?", (quando, id_regola))


# ── impostazioni e posta ───────────────────────────────────────────────────

def impostazione(chiave: str) -> str | None:
    with connessione() as conn:
        riga = conn.execute(
            "SELECT valore FROM settings WHERE chiave = ?", (chiave,)
        ).fetchone()
    return riga["valore"] if riga else None


def scrivi_impostazione(chiave: str, valore: str) -> None:
    with connessione() as conn:
        conn.execute(
            "INSERT INTO settings (chiave, valore) VALUES (?, ?)"
            " ON CONFLICT(chiave) DO UPDATE SET valore = excluded.valore",
            (chiave, valore),
        )


def registra_email(destinatari: list[str], con_foto: bool) -> None:
    with connessione() as conn:
        conn.execute(
            "INSERT INTO emails (at, destinatari, con_foto) VALUES (?, ?, ?)",
            (adesso(), ", ".join(destinatari), int(con_foto)),
        )


def email_inviate_oggi() -> int:
    """
    Quante ne sono partite da mezzanotte in poi.

    Serve al limite giornaliero, che non è una cortesia verso il provider: è la
    difesa contro il caso in cui qualcosa si inneschi in continuazione e la
    casella di chi deve preoccuparsi si riempia di avvisi identici.
    """
    oggi = datetime.now(timezone.utc).date().isoformat()
    with connessione() as conn:
        riga = conn.execute(
            "SELECT COUNT(*) c FROM emails WHERE at >= ?", (oggi,)
        ).fetchone()
    return riga["c"]


def ultime_email(quante: int = 10) -> list[dict[str, Any]]:
    with connessione() as conn:
        righe = conn.execute(
            "SELECT * FROM emails ORDER BY id DESC LIMIT ?", (quante,)
        ).fetchall()
    return [dict(r) for r in righe]


# ── stato corrente dei dispositivi ─────────────────────────────────────────

# Volutamente **non** su disco: è quello che un dispositivo sta facendo adesso,
# non una cronaca di cosa ha fatto. Al riavvio della piattaforma si svuota, e
# si riempie da solo al primo battito di ciascuno — venti secondi.
_stato_corrente: dict[str, dict[str, Any]] = {}

# **Quando quello stato è stato detto**, che non è quando il dispositivo ha
# parlato l'ultima volta. `last_seen_at` si muove a ogni chiamata autenticata,
# anche quelle che non portano stato: usarlo come età del dato farebbe sembrare
# fresca una posizione vecchia ogni volta che il robot chiede qualcos'altro.
# Un'età sbagliata è peggio di un'età mancante, perché nessuno la controlla.
_stato_detto_il: dict[str, str] = {}


def aggiorna_stato(device_id: str, stato: dict[str, Any] | None) -> None:
    if not stato:
        return

    # Un cambio di stanza nel registro, e **solo** il cambio: il battito passa
    # ogni venti secondi, e scriverne uno per ciascuno renderebbe il registro
    # illeggibile proprio nei momenti in cui serve rileggerlo. Così invece
    # resta la traccia di dove il robot è andato durante la giornata.
    prima = _stato_corrente.get(device_id, {}).get("location", _MAI_VISTO)
    adesso_dove = stato.get("location")
    if prima is _MAI_VISTO and "location" in stato:
        # La prima volta dopo un avvio. **Merita una riga**: lo stato vive in
        # memoria, quindi a ogni riavvio la piattaforma riparte senza sapere
        # dove sono i dispositivi, e questa riga è l'unico posto in cui si vede
        # che l'ha riimparato — e quanto ci ha messo. Senza, l'unico modo di
        # accorgersene era chiedere al robot dove fosse e sentirsi rispondere
        # «non lo so» mentre stava fermo alla base.
        log.info(
            "[%s] posizione appresa: %s", device_id, adesso_dove or "sconosciuta",
        )
    elif prima is not _MAI_VISTO and prima != adesso_dove:
        log.info(
            "[%s] posizione: %s → %s",
            device_id, prima or "sconosciuta", adesso_dove or "sconosciuta",
        )

    _stato_corrente[device_id] = stato
    _stato_detto_il[device_id] = adesso()


# Distingue «non ha mai riferito una posizione» da «ha riferito di non saperla»,
# che sono due cose diverse e solo la seconda merita una riga nel registro.
_MAI_VISTO = object()


def stato_corrente(device_id: str) -> dict[str, Any]:
    return _stato_corrente.get(device_id, {})


def stato_detto_il(device_id: str) -> str | None:
    """
    Quando questo dispositivo ha riferito il suo stato, o `None` se non l'ha
    mai fatto da quando la piattaforma è accesa.

    `None` non vuol dire «spento»: lo stato vive in memoria e al riavvio si
    svuota. Chi legge deve poter distinguere **non lo so ancora** da **lo so e
    risale a un'ora fa**, e con un solo campo non si può.
    """
    return _stato_detto_il.get(device_id)


# ── esecuzioni immediate ───────────────────────────────────────────────────

# «Esegui adesso» è una cosa che si chiede a mano e che vale finché non è
# stata fatta: non è un compito programmato e non ha senso conservarla. Se la
# piattaforma si riavvia prima che il dispositivo se la sia presa, si ripete il
# clic — molto meglio di un ordine che riemerge da un riavvio senza che nessuno
# lo stesse più aspettando.
_da_eseguire: dict[str, list[tuple[int, int | None]]] = {}


def accoda_subito(device_id: str, plan_id: int, regola_id: int | None = None,
                  comando_id: int | None = None) -> None:
    _da_eseguire.setdefault(device_id, []).append((plan_id, regola_id, comando_id))


def preleva_subito(device_id: str) -> tuple[int, int | None, int | None] | None:
    coda = _da_eseguire.get(device_id)
    return coda.pop(0) if coda else None


def svuota_subito(device_id: str) -> int:
    """
    Butta via le esecuzioni chieste a mano e non ancora partite. Quante erano.

    **Fermare vuol dire anche «non ricominciare».** Il 28 agosto il pulsante
    Ferma ha tolto il piano in corso e venti secondi dopo ne è partito un altro:
    in coda c'era un secondo «esegui subito» premuto poco prima, e nessuno
    l'aveva tolto. Da fuori è indistinguibile da uno stop che non funziona — e
    chi sta cercando di fermare un robot non deve trovarsi a indovinare.
    """
    return len(_da_eseguire.pop(device_id, []))


def qualcuno_aspetta(device_id: str) -> int:
    """
    Quante esecuzioni chieste a mano sono in coda per questo dispositivo.
    Guardare senza prendere: serve a poter dire perché non partono.
    """
    return len(_da_eseguire.get(device_id, ()))


# ── eventi ─────────────────────────────────────────────────────────────────

# Come per le immagini si conservano gli ultimi, non tutti. Un rilevatore di
# presenza acceso ventiquattr'ore su ventiquattro riempirebbe il disco di
# cronaca di una casa, che è la cosa che questo sistema deve evitare di fare.
EVENTI_CONSERVATI = 500


def registra_evento(device_id: str, tipo: str, dati: dict[str, Any] | None) -> int:
    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO events (at, device_id, tipo, dati) VALUES (?, ?, ?, ?)",
            (adesso(), device_id, tipo,
             json.dumps(dati, ensure_ascii=False) if dati else None),
        )
        nuovo = cursore.lastrowid
        conn.execute(
            "DELETE FROM events WHERE device_id = ? AND id NOT IN"
            " (SELECT id FROM events WHERE device_id = ? ORDER BY id DESC LIMIT ?)",
            (device_id, device_id, EVENTI_CONSERVATI),
        )
    return nuovo


#: I tipi di evento che l'amministrazione ha deciso di non vedere più.
#:
#: **Nascondere, non cancellare.** Con ottocento righe un pulsante per riga è
#: un lavoro che non finisce: domani sono novecento. Quello che dà fastidio non
#: è *quell'evento*, è *quel tipo* — e nasconderlo vale anche per quelli che
#: devono ancora arrivare.
#:
#: Si tiene distinto dalla scadenza, che cancella davvero: questo è un filtro,
#: e un evento nascosto resta nel registro. Chi guarda deve poterlo sapere, e
#: la pagina lo scrive sempre in testa invece di far sparire le righe in
#: silenzio.
CHIAVE_EVENTI_NASCOSTI = "eventi_nascosti"


def tipi_nascosti() -> tuple[str, ...]:
    grezzo = impostazione(CHIAVE_EVENTI_NASCOSTI) or ""
    return tuple(t for t in (x.strip() for x in grezzo.split(",")) if t)


def nascondi_tipo(tipo: str) -> None:
    tipo = (tipo or "").strip()
    if not tipo:
        return
    attuali = tipi_nascosti()
    if tipo in attuali:
        return
    scrivi_impostazione(CHIAVE_EVENTI_NASCOSTI, ",".join((*attuali, tipo)))
    log.info("Eventi: il tipo %r non verrà più mostrato", tipo)


def mostra_tipo(tipo: str) -> None:
    tipo = (tipo or "").strip()
    restanti = tuple(t for t in tipi_nascosti() if t != tipo)
    scrivi_impostazione(CHIAVE_EVENTI_NASCOSTI, ",".join(restanti))
    log.info("Eventi: il tipo %r torna visibile", tipo)


def _dove_eventi(device_id: str | None,
                 tipi: Sequence[str] | None,
                 esclusi: Sequence[str] | None = None) -> tuple[str, list[Any]]:
    """
    La clausola `WHERE` e i suoi valori, costruita una volta per le due query.

    **Il filtro per tipo si fa qui e non dopo.** Prendere le ultime duecento
    righe e scartarne l'ottanta per cento in Python vuol dire mostrarne quaranta
    e far credere che siano tutte: chi filtra per vedere meglio otterrebbe anche
    di vedere meno indietro nel tempo, senza che niente glielo dica.
    """
    condizioni, valori = [], []
    if device_id:
        condizioni.append("device_id = ?")
        valori.append(device_id)
    if tipi:
        condizioni.append(f"tipo IN ({', '.join('?' * len(tipi))})")
        valori.extend(tipi)
    if esclusi:
        condizioni.append(f"tipo NOT IN ({', '.join('?' * len(esclusi))})")
        valori.extend(esclusi)
    return (" WHERE " + " AND ".join(condizioni) if condizioni else ""), valori


def eventi(quanti: int = 30, device_id: str | None = None,
           tipi: Sequence[str] | None = None,
           esclusi: Sequence[str] | None = None) -> list[dict[str, Any]]:
    dove, valori = _dove_eventi(device_id, tipi, esclusi)
    with connessione() as conn:
        righe = conn.execute(
            f"SELECT * FROM events{dove} ORDER BY id DESC LIMIT ?",
            (*valori, quanti),
        ).fetchall()
    return [dict(r) for r in righe]


def conta_eventi(device_id: str | None = None,
                 tipi: Sequence[str] | None = None,
                 esclusi: Sequence[str] | None = None) -> int:
    dove, valori = _dove_eventi(device_id, tipi, esclusi)
    with connessione() as conn:
        riga = conn.execute(
            f"SELECT COUNT(*) c FROM events{dove}", valori
        ).fetchone()
    return riga["c"]


def eventi_oggi(tipo: str) -> int:
    """
    Quanti eventi di un certo tipo da mezzanotte in poi.

    Serve ai limiti giornalieri degli avvisi, come `email_inviate_oggi` serve a
    quello della posta. Qui però **non c'è una tabella apposta**: gli avvisi su
    Telegram si contano dalla loro traccia fra gli eventi, che c'era già. Una
    seconda tabella identica a `emails` avrebbe voluto dire una terza il giorno
    che si aggiunge un terzo canale.
    """
    oggi = datetime.now(timezone.utc).date().isoformat()
    with connessione() as conn:
        riga = conn.execute(
            "SELECT COUNT(*) c FROM events WHERE tipo = ? AND at >= ?", (tipo, oggi)
        ).fetchone()
    return riga["c"]


# ── piani e compiti programmati ────────────────────────────────────────────

def salva_piano(nome: str, descrizione: str, passi: list[dict[str, Any]]) -> int:
    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO plans (at, nome, descrizione, passi) VALUES (?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), nome.strip(),
             descrizione.strip(), json.dumps(passi, ensure_ascii=False)),
        )
        return cursore.lastrowid


def piani() -> list[dict[str, Any]]:
    with connessione() as conn:
        righe = conn.execute("SELECT * FROM plans ORDER BY nome").fetchall()
    return [dict(r) for r in righe]


def piano(id_piano: int) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute("SELECT * FROM plans WHERE id = ?", (id_piano,)).fetchone()
    return dict(riga) if riga else None


def aggiorna_piano(id_piano: int, nome: str, descrizione: str,
                   passi: list[dict[str, Any]]) -> bool:
    """
    Riscrive un piano **al suo posto**, tenendo l'id.

    Tenere l'id è tutto il punto: compiti e regole puntano al piano per numero,
    non per nome. Cancellare e risalvare — la scorciatoia ovvia — porterebbe via
    con sé le programmazioni delle otto e le regole notturne, per un errore di
    battitura corretto. Anche il nome quindi si può cambiare senza rompere
    niente, compreso il richiamo a voce, che l'elenco dei nomi se lo ricostruisce
    a ogni frase.

    Un piano già partito non se ne accorge: i passi in corso sono stati copiati
    in memoria quando l'esecuzione è cominciata.
    """
    with connessione() as conn:
        return conn.execute(
            "UPDATE plans SET nome = ?, descrizione = ?, passi = ? WHERE id = ?",
            (nome.strip(), descrizione.strip(),
             json.dumps(passi, ensure_ascii=False), id_piano),
        ).rowcount > 0


def elimina_piano(id_piano: int) -> bool:
    with connessione() as conn:
        conn.execute("DELETE FROM tasks WHERE plan_id = ?", (id_piano,))
        return conn.execute("DELETE FROM plans WHERE id = ?", (id_piano,)).rowcount > 0


def salva_compito(plan_id: int, device_id: str, ora: str, giorni: str) -> int:
    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO tasks (at, plan_id, device_id, ora, giorni) VALUES (?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), plan_id, device_id, ora, giorni),
        )
        return cursore.lastrowid


def compiti(device_id: str | None = None) -> list[dict[str, Any]]:
    """I compiti con accanto il nome del piano: serve sempre insieme."""
    with connessione() as conn:
        base = (
            "SELECT t.*, p.nome AS piano_nome, p.passi AS piano_passi"
            " FROM tasks t JOIN plans p ON p.id = t.plan_id"
        )
        if device_id:
            righe = conn.execute(
                base + " WHERE t.device_id = ? ORDER BY t.ora", (device_id,)
            ).fetchall()
        else:
            righe = conn.execute(base + " ORDER BY t.ora").fetchall()
    return [dict(r) for r in righe]


def elimina_compito(id_compito: int) -> bool:
    with connessione() as conn:
        return conn.execute("DELETE FROM tasks WHERE id = ?", (id_compito,)).rowcount > 0


def segna_compito_preso(id_compito: int, quando: str) -> None:
    with connessione() as conn:
        conn.execute("UPDATE tasks SET preso_il = ? WHERE id = ?", (quando, id_compito))


def segna_compito_concluso(id_compito: int, quando: str, esito: str) -> None:
    with connessione() as conn:
        conn.execute(
            "UPDATE tasks SET eseguito_il = ?, preso_il = NULL, esito = ? WHERE id = ?",
            (quando, esito, id_compito),
        )


def libera_compito(id_compito: int) -> None:
    """Riarma un compito consegnato che non è mai stato concluso."""
    with connessione() as conn:
        conn.execute("UPDATE tasks SET preso_il = NULL WHERE id = ?", (id_compito,))


# ── luoghi e ambito della conoscenza ───────────────────────────────────────

#: Una nota o un contenuto legati a un luogo si vedono **anche da altrove**,
#: solo messi più in basso. È il comportamento di una casa: chi chiede dal
#: soggiorno dove sono le medicine deve ottenere la risposta, anche se quella
#: nota parla della cucina.
AMBITO_GLOBALE = "globale"

#: Si vedono **solo lì**. È il comportamento di un'esposizione: davanti alla
#: Tonale le schede delle altre undici auto non sono contesto utile, sono il
#: modo più diretto di far rispondere con i dati di quella sbagliata.
AMBITO_LOCALE = "locale"

AMBITI = (AMBITO_GLOBALE, AMBITO_LOCALE)


def ambito() -> str:
    """Come si comporta la conoscenza legata a un luogo. Predefinito: globale."""
    valore = impostazione("ambito")
    return valore if valore in AMBITI else AMBITO_GLOBALE


def scrivi_ambito(valore: str) -> bool:
    if valore not in AMBITI:
        return False
    scrivi_impostazione("ambito", valore)
    log.info("Ambito della conoscenza: %s", valore)
    return True


def luoghi() -> list[str]:
    """
    Tutti i posti che esistono, presi dalle mappe dei dispositivi.

    **Non si scrivono a mano.** Una nota legata a «cucina» quando la mappa dice
    «Cucina» non si attiverebbe mai, e non lo direbbe: sarebbe una nota che
    esiste e non arriva. Lo stesso motivo per cui `goto_location` valida contro
    la mappa invece di fidarsi del nome.

    In un impianto diverso da una casa la mappa contiene altro — in un
    concessionario un punto per ogni auto — e questa funzione continua a
    rispondere alla stessa domanda: quali sono i posti in cui il robot può
    trovarsi, e quindi a cosa si può legare qualcosa.
    """
    trovati: set[str] = set()
    for dispositivo in elenco_dispositivi():
        manifest = leggi_manifest(dispositivo["device_id"]) or {}
        trovati.update((manifest.get("context") or {}).get("locations") or [])
    return sorted(trovati)


def luogo_noto(nome: str | None) -> bool:
    return bool(nome) and nome in luoghi()


# ── conoscenza ─────────────────────────────────────────────────────────────

def aggiungi_nota(titolo: str, testo: str, device_id: str | None,
                  dove: str | None = None) -> int:
    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO knowledge (at, device_id, dove, titolo, testo)"
            " VALUES (?, ?, ?, ?, ?)",
            (datetime.now(timezone.utc).isoformat(), device_id, dove or None,
             titolo.strip(), testo.strip()),
        )
        return cursore.lastrowid


def note(device_id: str | None = None, solo_di_questo: bool = False) -> list[dict[str, Any]]:
    """
    Le note che valgono per un dispositivo: le sue **più** quelle di casa.

    Le note generali si applicano a tutti perché la maggior parte di ciò che
    conta — gli orari delle medicine, chi chiamare — riguarda la persona, non
    il robot. Legarle a un dispositivo vorrebbe dire riscriverle a ogni
    telecamera che si aggiunge.
    """
    with connessione() as conn:
        if device_id is None:
            righe = conn.execute("SELECT * FROM knowledge ORDER BY id").fetchall()
        elif solo_di_questo:
            righe = conn.execute(
                "SELECT * FROM knowledge WHERE device_id = ? ORDER BY id", (device_id,)
            ).fetchall()
        else:
            righe = conn.execute(
                "SELECT * FROM knowledge WHERE device_id IS NULL OR device_id = ? ORDER BY id",
                (device_id,),
            ).fetchall()
    return [dict(r) for r in righe]


def elimina_nota(id_nota: int) -> bool:
    with connessione() as conn:
        return conn.execute("DELETE FROM knowledge WHERE id = ?", (id_nota,)).rowcount > 0


# ── contenuti multimediali ─────────────────────────────────────────────────

CARTELLA_CONTENUTI = Path(__file__).resolve().parent.parent / "contenuti"

#: I tipi che il robot sa mettere in scena, e cosa vuol dire ciascuno.
#: `immagine` è l'unico che ha bisogno di una durata: le altre finiscono
#: quando finisce il contenuto.
#:
#: `youtube` non è un quarto tipo da scegliere: **è un video riconosciuto**.
#: Non compare nel modulo e nessuno lo digita — lo mette `salva_contenuto`
#: quando l'indirizzo è di YouTube. Chi aggiunge un contenuto fa la cosa ovvia,
#: «è un video», e non deve sapere che dietro cambia il lettore.
TIPI_CONTENUTO = ("video", "immagine", "audio")

#: I tipi che possono stare nel database, compresi quelli che nascono da soli.
TIPI_IN_LIBRERIA = TIPI_CONTENUTO + ("youtube",)

#: Da un indirizzo di YouTube al suo identificativo, o niente.
#:
#: Qui dedurre dall'indirizzo è **giusto**, al contrario di `continuo`: un link
#: `youtube.com/watch?v=…` non è ambiguo, è una pagina HTML che solo il lettore
#: incorporato di YouTube sa riprodurre. Un `.mp3` poteva essere una canzone o
#: una radio e nessuno poteva saperlo guardandolo; qui invece la cosa si vede.
_YOUTUBE = re.compile(
    r"^https?://(?:www\.|m\.)?(?:"
    r"youtube\.com/(?:watch\?(?:[^#]*&)?v=|embed/|shorts/|live/)"
    r"|youtube-nocookie\.com/embed/"
    r"|youtu\.be/"
    r")([A-Za-z0-9_-]{11})"
)


def id_youtube(url: str | None) -> str | None:
    """L'identificativo di un video di YouTube dentro un indirizzo, o niente.

    Gli undici caratteri sono la lunghezza fissa di un id di YouTube, ed è il
    motivo per cui si possono riconoscere in mezzo a una query con dieci altri
    parametri. Si accettano le quattro forme in cui la gente copia un link —
    `watch?v=`, `youtu.be/`, `/embed/`, `/shorts/` — perché chi incolla prende
    quello che gli dà il browser e non pensa a normalizzarlo.
    """
    trovato = _YOUTUBE.match((url or "").strip())
    return trovato.group(1) if trovato else None

#: Quanto resta in scena un'immagine se nessuno lo dice.
SECONDI_IMMAGINE = 20


def salva_contenuto(nome: str, tipo: str, url: str | None,
                    dati: bytes | None, nome_file: str | None,
                    secondi: int | None, dove: str | None = None,
                    continuo: bool = False) -> int:
    """
    Registra un contenuto: caricato se arrivano dei byte, collegato se arriva
    un indirizzo.

    Il file prende un nome nuovo e casuale invece di quello di partenza. Non è
    prudenza astratta: il nome scelto da chi carica arriva da fuori, e un
    `../` dentro un nome di file è il modo più vecchio che esiste di scrivere
    dove non si dovrebbe. L'estensione si conserva perché serve al lettore
    video di Android per capire cosa ha davanti.
    """
    # Il tipo può cambiare qui, e solo qui: un indirizzo di YouTube diventa
    # `youtube` qualunque cosa abbia scelto chi compilava il modulo. Chi
    # aggiunge un contenuto dice **cos'è** — un video — e la piattaforma decide
    # **come si riproduce**, che è una cosa sua.
    if tipo == "video" and id_youtube(url):
        tipo = "youtube"

    riferimento = None
    if dati is not None:
        CARTELLA_CONTENUTI.mkdir(parents=True, exist_ok=True)
        coda = Path(nome_file or "").suffix.lower()[:8]
        if not coda.isascii() or not coda.lstrip(".").isalnum():
            coda = ""
        riferimento = secrets.token_hex(8) + coda
        (CARTELLA_CONTENUTI / riferimento).write_bytes(dati)

    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO media (at, nome, tipo, dove, url, file, bytes, secondi, continuo)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (adesso(), nome.strip(), tipo, dove or None, url, riferimento,
             len(dati) if dati is not None else None, secondi,
             # Solo un collegamento può essere continuo: un file caricato ha
             # una fine per costruzione, e segnarlo senza fine vorrebbe dire
             # che il passo di piano non si chiuderebbe mai.
             1 if (continuo and url) else 0),
        )
        return cursore.lastrowid


def contenuti() -> list[dict[str, Any]]:
    with connessione() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM media ORDER BY nome")]


def contenuto(id_contenuto: int) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute("SELECT * FROM media WHERE id = ?", (id_contenuto,)).fetchone()
    return dict(riga) if riga else None


def contenuto_per_nome(nome: str) -> dict[str, Any] | None:
    """
    Il contenuto chiamato così, senza badare a maiuscole e spazi.

    Il nome arriva da qualcuno che parla: «metti il video del compleanno» non
    produrrà mai la stessa stringa due volte di fila. Confrontare alla lettera
    farebbe fallire il novanta per cento delle richieste giuste.
    """
    cercato = " ".join(nome.split()).casefold()
    for c in contenuti():
        if " ".join(c["nome"].split()).casefold() == cercato:
            return c
    return None


def elimina_contenuto(id_contenuto: int) -> bool:
    riga = contenuto(id_contenuto)
    if riga is None:
        return False
    if riga["file"]:
        (CARTELLA_CONTENUTI / riga["file"]).unlink(missing_ok=True)
    with connessione() as conn:
        conn.execute("DELETE FROM media WHERE id = ?", (id_contenuto,))
    return True


# ── immagini ───────────────────────────────────────────────────────────────

CARTELLA_IMMAGINI = Path(__file__).resolve().parent.parent / "immagini"


def salva_immagine(
    device_id: str,
    jpeg: bytes,
    larghezza: int | None,
    altezza: int | None,
    action_id: str | None,
) -> int:
    """
    Scrive il JPEG su disco e ne registra i metadati.

    **Le immagini non escono di casa** (principio 2 delle specifiche): restano
    sul disco della piattaforma, che è il Mac in salotto. È la ragione per cui
    tutta l'elaborazione è locale, e va mantenuta anche quando arriverà la
    visione automatica.
    """
    cartella = CARTELLA_IMMAGINI / device_id
    cartella.mkdir(parents=True, exist_ok=True)

    quando = datetime.now(timezone.utc)
    nome = quando.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3) + ".jpg"
    (cartella / nome).write_bytes(jpeg)

    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO images (at, device_id, file, bytes, width, height, action_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (quando.isoformat(), device_id, f"{device_id}/{nome}",
             len(jpeg), larghezza, altezza, action_id),
        )
        nuovo = cursore.lastrowid

        # Si conservano le ultime, non tutte: è casa di qualcuno, e un archivio
        # fotografico che cresce all'infinito non è una funzione, è un rischio.
        vecchie = conn.execute(
            "SELECT id, file FROM images WHERE device_id = ? AND id NOT IN"
            " (SELECT id FROM images WHERE device_id = ? ORDER BY id DESC LIMIT ?)",
            (device_id, device_id, IMMAGINI_CONSERVATE),
        ).fetchall()
        for riga in vecchie:
            (CARTELLA_IMMAGINI / riga["file"]).unlink(missing_ok=True)
            conn.execute("DELETE FROM images WHERE id = ?", (riga["id"],))

    return nuovo


def ultime_immagini(quante: int = 24, device_id: str | None = None) -> list[dict[str, Any]]:
    with connessione() as conn:
        if device_id:
            righe = conn.execute(
                "SELECT * FROM images WHERE device_id = ? ORDER BY id DESC LIMIT ?",
                (device_id, quante),
            ).fetchall()
        else:
            righe = conn.execute(
                "SELECT * FROM images ORDER BY id DESC LIMIT ?", (quante,)
            ).fetchall()
    return [dict(r) for r in righe]


def immagine(id_immagine: int) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute("SELECT * FROM images WHERE id = ?", (id_immagine,)).fetchone()
    return dict(riga) if riga else None


def elimina_immagine(id_immagine: int) -> bool:
    """
    Toglie di mezzo una fotografia: prima il file, poi la riga.

    In quest'ordine di proposito. Se saltasse la corrente in mezzo, resterebbe
    una riga che punta a un file mancante — visibile e rimediabile — invece di
    un file dell'interno di casa che nessuna interfaccia mostra più ma che è
    ancora sul disco. Fra i due residui possibili, il meno grave è il primo.
    """
    riga = immagine(id_immagine)
    if riga is None:
        return False

    (CARTELLA_IMMAGINI / riga["file"]).unlink(missing_ok=True)
    with connessione() as conn:
        conn.execute("DELETE FROM images WHERE id = ?", (id_immagine,))
    return True


def conta_immagini(device_id: str | None = None) -> int:
    with connessione() as conn:
        if device_id:
            riga = conn.execute(
                "SELECT COUNT(*) c FROM images WHERE device_id = ?", (device_id,)
            ).fetchone()
        else:
            riga = conn.execute("SELECT COUNT(*) c FROM images").fetchone()
    return riga["c"]


def revoca_chiave(device_id: str) -> None:
    """
    Invalida la API key del dispositivo senza dimenticarlo.

    Il `device_id`, il manifest e la storia restano: il robot dovrà solo
    riaccoppiarsi con un codice nuovo. È il comportamento previsto da §5 —
    revocare non deve far perdere l'identità del dispositivo.
    """
    with connessione() as conn:
        conn.execute(
            "UPDATE devices SET api_key = ? WHERE device_id = ?",
            ("revocata:" + secrets.token_urlsafe(16), device_id),
        )


def segna_visto(device_id: str, ip: str | None) -> None:
    """
    Aggiorna dove si trova il dispositivo, a ogni contatto.

    È la "rubrica" di §5.1: la piattaforma impara da sola l'indirizzo del robot
    dalla richiesta HTTP, e nessuno deve digitarlo. In sviluppo serve anche a
    ritrovarlo per l'ADB quando il DHCP glielo cambia sotto i piedi.
    """
    with connessione() as conn:
        conn.execute(
            "UPDATE devices SET last_seen_at = ?, last_seen_ip = ? WHERE device_id = ?",
            (adesso(), ip, device_id),
        )


# ── mappe dei dispositivi ──────────────────────────────────────────────────

def scrivi_mappa(device_id: str, mappa: dict[str, Any]) -> None:
    """
    Conserva **l'ultima** mappa di un dispositivo, sostituendo la precedente.

    Una mappa è uno stato corrente, non una cronaca: tenerne lo storico
    vorrebbe dire conservare decine di megabyte di piante vecchie che nessuno
    riaprirà. Se un giorno servisse sapere com'era prima, è un'altra funzione
    con un'altra ragione — e andrà chiesta, non trovata lì per caso.
    """
    with connessione() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO mappe (device_id, at, dati) VALUES (?, ?, ?)",
            (device_id, datetime.now(timezone.utc).isoformat(), json.dumps(mappa)),
        )


def mappa(device_id: str) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute(
            "SELECT at, dati FROM mappe WHERE device_id = ?", (device_id,)
        ).fetchone()
    if riga is None:
        return None
    dati = json.loads(riga["dati"])
    dati["ricevuta"] = riga["at"]
    return dati


def mappe_note() -> list[dict[str, Any]]:
    """Per l'amministrazione: chi ha mandato una mappa, quando, e quanto grossa."""
    with connessione() as conn:
        righe = conn.execute(
            "SELECT device_id, at, LENGTH(dati) AS byte FROM mappe ORDER BY device_id"
        ).fetchall()
    return [dict(r) for r in righe]


# ── clienti applicativi ────────────────────────────────────────────────────
#
# Un cliente **non è un dispositivo e non è un tecnico**: è un'applicazione che
# legge, come O.C.I.O. Finora la piattaforma sapeva essere due cose — una porta
# per i dispositivi, in scrittura, e delle pagine per chi si siede davanti — e
# questa è la terza.
#
# La chiave sta in chiaro, come quelle dei dispositivi: chi può leggere questo
# database ha già vinto, e fingere il contrario con un'impronta darebbe una
# sicurezza che non c'è. La difesa vera è che il file non esca di qui.

def crea_cliente(nome: str) -> str:
    chiave = secrets.token_urlsafe(32)
    with connessione() as conn:
        conn.execute(
            "INSERT INTO clienti (nome, api_key, creato_il) VALUES (?, ?, ?)",
            (nome, chiave, datetime.now(timezone.utc).isoformat()),
        )
    log.info("Cliente «%s» creato", nome)
    return chiave


def cliente_per_api_key(api_key: str) -> dict[str, Any] | None:
    """Chi è, se la chiave vale ancora. Aggiorna quando l'ha usata."""
    with connessione() as conn:
        riga = conn.execute(
            "SELECT * FROM clienti WHERE api_key = ? AND revocato = 0", (api_key,)
        ).fetchone()
        if riga is not None:
            conn.execute(
                "UPDATE clienti SET visto_la = ? WHERE id = ?",
                (datetime.now(timezone.utc).isoformat(), riga["id"]),
            )
    return dict(riga) if riga is not None else None


def revoca_cliente(id_cliente: int) -> bool:
    """
    Revoca **senza toccare i dispositivi**: è la ragione per cui i clienti
    hanno una tabella loro. Cambiare la chiave di O.C.I.O. non deve costringere
    un robot a riaccoppiarsi.
    """
    with connessione() as conn:
        return conn.execute(
            "UPDATE clienti SET revocato = 1 WHERE id = ?", (id_cliente,)
        ).rowcount > 0


def elenco_clienti() -> list[dict[str, Any]]:
    with connessione() as conn:
        righe = conn.execute(
            "SELECT id, nome, creato_il, revocato, visto_la FROM clienti ORDER BY id"
        ).fetchall()
    return [dict(r) for r in righe]


# ── comandi chiesti da un cliente ──────────────────────────────────────────

def crea_comando(device_id: str, plan_id: int, procedura: str,
                 chiesto_da: str) -> int:
    with connessione() as conn:
        cursore = conn.execute(
            "INSERT INTO comandi (device_id, plan_id, procedura, chiesto_da,"
            " chiesto_il) VALUES (?, ?, ?, ?, ?)",
            (device_id, plan_id, procedura, chiesto_da, adesso()),
        )
    return cursore.lastrowid


def segna_comando_consegnato(id_comando: int) -> None:
    """
    Il dispositivo se l'è preso. **Non vuol dire che l'ha fatto**, e sono due
    istanti diversi apposta: fra consegna e conclusione c'è tutto il viaggio,
    ed è proprio lì che un operatore si chiede se deve alzarsi.
    """
    with connessione() as conn:
        conn.execute(
            "UPDATE comandi SET consegnato_il = ? WHERE id = ? AND consegnato_il IS NULL",
            (adesso(), id_comando),
        )


def segna_interrotto(piano: dict[str, Any] | None, esito: str) -> None:
    """
    Chiude il comando e il compito che un piano fermato stava servendo.

    **Fermare lasciava le righe aperte.** Il pulsante toglieva il piano dalla
    memoria e registrava l'evento, ma nessuno scriveva l'esito dell'ordine che
    quel piano eseguiva: nel cruscotto restava «in corso» per sempre, a robot
    fermo. Misurato il 30 ottobre 2026 su «Tour Fotografico», fermato da
    O.C.I.O. e rimasto appeso.

    Due righe e non una perché finiscono per ragioni diverse e vanno in
    registri diversi — ma fermate dallo stesso gesto, quindi qui insieme.
    """
    if not piano:
        return
    if piano.get("comando") is not None:
        segna_comando_concluso(piano["comando"], esito)
    if piano.get("compito") is not None:
        segna_compito_concluso(piano["compito"], adesso(), esito)


def segna_comando_concluso(id_comando: int, esito: str) -> None:
    with connessione() as conn:
        conn.execute(
            "UPDATE comandi SET concluso_il = ?, esito = ?"
            " WHERE id = ? AND concluso_il IS NULL",
            (adesso(), esito, id_comando),
        )


def comando(id_comando: int) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute(
            "SELECT * FROM comandi WHERE id = ?", (id_comando,)
        ).fetchone()
    return dict(riga) if riga else None


def comandi(quanti: int = 50, device_id: str | None = None) -> list[dict[str, Any]]:
    with connessione() as conn:
        if device_id:
            righe = conn.execute(
                "SELECT * FROM comandi WHERE device_id = ? ORDER BY id DESC LIMIT ?",
                (device_id, quanti),
            ).fetchall()
        else:
            righe = conn.execute(
                "SELECT * FROM comandi ORDER BY id DESC LIMIT ?", (quanti,)
            ).fetchall()
    return [dict(r) for r in righe]


def piano_per_nome(nome: str) -> dict[str, Any] | None:
    with connessione() as conn:
        riga = conn.execute("SELECT * FROM plans WHERE nome = ?", (nome,)).fetchone()
    return dict(riga) if riga else None


# ── conservazione delle immagini (O-19) ────────────────────────────────────

#: Per quanti giorni si tengono le fotografie. **Zero vuol dire per sempre**, ed
#: è il valore di partenza di proposito: cancellare le immagini di una
#: struttura è una decisione che qualcuno deve prendere, non un comportamento
#: che si accende da solo al primo avvio. O-19 chiede che la durata sia
#: «decisa prima», e una durata predefinita non è decisa da nessuno.
CHIAVE_CONSERVAZIONE = "conservazione_immagini_giorni"


def giorni_di_conservazione() -> int:
    try:
        return max(0, int(impostazione(CHIAVE_CONSERVAZIONE) or 0))
    except ValueError:
        log.warning("Conservazione immagini illeggibile: le tengo tutte")
        return 0


def immagini_scadute(giorni: int) -> list[dict[str, Any]]:
    if giorni <= 0:
        return []
    limite = (datetime.now(timezone.utc) - timedelta(days=giorni)).isoformat()
    with connessione() as conn:
        righe = conn.execute(
            "SELECT * FROM images WHERE at < ? ORDER BY id", (limite,)
        ).fetchall()
    return [dict(r) for r in righe]


def pulisci_immagini() -> int:
    """
    Cancella le fotografie scadute. **Restituisce quante**, perché una pulizia
    silenziosa che cancella troppo e una che non parte sono indistinguibili.
    """
    giorni = giorni_di_conservazione()
    scadute = immagini_scadute(giorni)
    for riga in scadute:
        elimina_immagine(riga["id"])
    if scadute:
        log.info("Conservazione: cancellate %d immagini oltre i %d giorni",
                 len(scadute), giorni)
    return len(scadute)


#: Per quanti giorni si tiene il **registro degli eventi**. Zero è per sempre,
#: come per le fotografie e per la stessa ragione: buttare via la memoria di
#: cosa è successo in una struttura è una decisione che qualcuno deve prendere.
#:
#: Perché serva una seconda manopola invece di riusare quella delle immagini:
#: le due cose non si somigliano. Una fotografia pesa, riprende una persona e
#: ha un consenso dietro; un evento pesa niente — 836 righe stanno in 380 KB —
#: e non riprende nessuno. Si tengono per ragioni diverse, e per tempi diversi:
#: è normale cancellare le immagini dopo tre giorni e tenere il registro un
#: anno.
CHIAVE_CONSERVAZIONE_EVENTI = "conservazione_eventi_giorni"


def giorni_di_conservazione_eventi() -> int:
    try:
        return max(0, int(impostazione(CHIAVE_CONSERVAZIONE_EVENTI) or 0))
    except ValueError:
        log.warning("Conservazione eventi illeggibile: li tengo tutti")
        return 0


def conta_eventi_scaduti(giorni: int) -> int:
    """
    Quanti eventi cadrebbero. **Si conta senza caricarli**: il registro cresce
    all'infinito per definizione, e tirarsi in memoria diecimila righe per
    contarle è il modo di far morire la pagina che doveva avvisare.
    """
    if giorni <= 0:
        return 0
    limite = (datetime.now(timezone.utc) - timedelta(days=giorni)).isoformat()
    with connessione() as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM events WHERE at < ?", (limite,)
        ).fetchone()[0]


def pulisci_eventi() -> int:
    """
    Cancella gli eventi scaduti, e dice quanti.

    **Una presa in carico non si perde.** Il cruscotto, quando qualcuno prende
    in carico un allarme, si copia tipo e data dell'evento nella propria
    tabella invece di tenere solo il numero: è scritto apposta così, e grazie a
    quello una scheda chiusa resta leggibile anche quando l'evento che l'ha
    generata è stato cancellato da qui.
    """
    giorni = giorni_di_conservazione_eventi()
    if giorni <= 0:
        return 0
    limite = (datetime.now(timezone.utc) - timedelta(days=giorni)).isoformat()
    with connessione() as conn:
        quanti = conn.execute(
            "DELETE FROM events WHERE at < ?", (limite,)
        ).rowcount
    if quanti:
        log.info("Conservazione: cancellati %d eventi oltre i %d giorni",
                 quanti, giorni)
    return quanti


# ── togliere di mezzo un dispositivo ───────────────────────────────────────

#: Dove un dispositivo lascia tracce. `devices` resta **per ultima**: se
#: qualcosa si rompe a metà, il dispositivo è ancora elencato e si vede cosa è
#: successo, invece di lasciare righe orfane di cui nessuno sa più a chi
#: appartenessero.
TABELLE_DEL_DISPOSITIVO = (
    "events", "images", "interactions", "knowledge", "tasks", "mappe",
    "comandi", "devices",
)


def cosa_sparirebbe(device_id: str) -> dict[str, int]:
    """
    Cosa verrebbe cancellato insieme al dispositivo. **Si conta prima.**

    Una cancellazione che non dice quanto sta per distruggere è una
    cancellazione che si fa per sbaglio: «togli il dispositivo di prova» e se
    ne vanno cinquecento eventi e dodici fotografie di un'altra cosa.
    """
    conti: dict[str, int] = {}
    with connessione() as conn:
        for tabella in TABELLE_DEL_DISPOSITIVO:
            if tabella == "devices":
                continue
            try:
                n = conn.execute(
                    f"SELECT COUNT(*) c FROM {tabella} WHERE device_id = ?",
                    (device_id,),
                ).fetchone()["c"]
            except sqlite3.OperationalError:
                # Una tabella che non c'è ancora — un database creato prima di
                # un aggiornamento. Non è un errore: non ha righe.
                continue
            if n:
                conti[tabella] = n
        # **Le regole non hanno `device_id`**: lo nominano in due campi
        # diversi. Una regola che punta a un dispositivo che non c'è più resta
        # lì a scattare a vuoto, quindi se ne va anche lei — e si conta a
        # parte, perché è l'unica cosa che qualcuno potrebbe voler salvare.
        n = conn.execute(
            "SELECT COUNT(*) c FROM rules WHERE da_device = ? OR su_device = ?",
            (device_id, device_id),
        ).fetchone()["c"]
        if n:
            conti["regole"] = n
    return conti


def elimina_dispositivo(device_id: str) -> dict[str, int]:
    """
    Toglie il dispositivo e tutto quello che ha lasciato dietro.

    **Prima i file, poi le righe**, come per una fotografia sola: se saltasse
    la corrente in mezzo resterebbero dei file senza riga — occupano spazio e
    si trovano — invece di righe che puntano a file spariti, che si scoprono
    solo quando qualcuno prova ad aprirli.
    """
    tolti = cosa_sparirebbe(device_id)

    with connessione() as conn:
        righe = conn.execute(
            "SELECT file FROM images WHERE device_id = ?", (device_id,)
        ).fetchall()
    for riga in righe:
        (CARTELLA_IMMAGINI / riga["file"]).unlink(missing_ok=True)

    with connessione() as conn:
        conn.execute(
            "DELETE FROM rules WHERE da_device = ? OR su_device = ?",
            (device_id, device_id),
        )
        for tabella in TABELLE_DEL_DISPOSITIVO:
            try:
                conn.execute(
                    f"DELETE FROM {tabella} WHERE device_id = ?", (device_id,)
                )
            except sqlite3.OperationalError:
                continue

    # Quello che vive in memoria se ne va con il resto, altrimenti il
    # dispositivo resterebbe «vivo» fino al prossimo riavvio della piattaforma.
    _stato_corrente.pop(device_id, None)
    _stato_detto_il.pop(device_id, None)
    _da_eseguire.pop(device_id, None)

    log.warning("Dispositivo %s eliminato: %s", device_id, tolti or "non aveva dati")
    return tolti
