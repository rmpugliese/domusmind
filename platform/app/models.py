"""Forme dei messaggi scambiati con i dispositivi. Rispecchiano SPECIFICHE.md §4-§6."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


# ── accoppiamento (§5) ─────────────────────────────────────────────────────

class PairRequest(BaseModel):
    device_id: str
    kind: str = "robot.temi"
    name: str | None = None
    pairing_code: str
    # Il dispositivo dichiara comunque il proprio indirizzo: con un proxy o un
    # NAT di mezzo, quello visto dalla connessione sarebbe sbagliato (§5.1).
    ip: str | None = None
    host: str | None = None


class PairResponse(BaseModel):
    device_id: str
    api_key: str


# ── manifest (§4) ──────────────────────────────────────────────────────────

class Manifest(BaseModel):
    capabilities: list[dict[str, Any]] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    # Stringa o oggetto `{name, description}`: la prima forma bastava finché
    # erano vuoti, la seconda è arrivata con la OAK-D, che gli eventi li
    # dichiara davvero e vuole poterli spiegare. Accettarle entrambe evita di
    # rompere un dispositivo già accoppiato per un cambio di forma.
    state: list[str | dict[str, Any]] = Field(default_factory=list)
    events: list[str | dict[str, Any]] = Field(default_factory=list)


class ManifestResponse(BaseModel):
    ok: bool
    capabilities: int
    locations: int


# ── interazione (§6) ───────────────────────────────────────────────────────

class DeviceState(BaseModel):
    battery: int | None = None
    charging: bool | None = None
    location: str | None = None
    busy: bool = False


class InteractRequest(BaseModel):
    device_id: str
    utterance: str
    session_id: str | None = None
    device_state: DeviceState = DeviceState()


class Action(BaseModel):
    action_id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class InteractResponse(BaseModel):
    session_id: str
    say: str | None = None
    action: Action | None = None
    end_turn: bool = True


class EventoRequest(BaseModel):
    """
    Quello che un dispositivo ha notato (§4.3).

    **Nessuna immagine.** Un evento dice che qualcosa è successo e quanto ci si
    può contare; se serve vedere, si scatta una foto con `capture_image`, che è
    un'azione separata e visibile. Tenere le due cose distinte è la ragione per
    cui una telecamera che sorveglia una casa può farlo senza trasmettere
    niente di quello che vede.
    """
    device_id: str
    type: str
    data: dict[str, Any] | None = None


class BattitoRequest(BaseModel):
    """
    Il battito: il dispositivo dice come sta e chiede se c'è qualcosa da fare.

    Una sola chiamata fa entrambe le cose (§3.1). L'iniziativa resta sempre del
    dispositivo, anche per i compiti programmati: nessun canale persistente,
    nessuna porta in ascolto dentro casa.
    """
    device_id: str
    # Quello che il dispositivo sa dire di sé in questo momento (§4.2). Chiave
    # libera di proposito: il robot riferisce la batteria, la telecamera se sta
    # guardando. Non viene conservato — è lo stato di adesso, non una cronaca.
    state: dict[str, Any] | None = None
    # Vero quando il robot sta già facendo qualcos'altro — conversando,
    # muovendosi, eseguendo un piano. La piattaforma non gli consegna niente:
    # la regola di precedenza sta in un posto solo (§7.3).
    busy: bool = False
    battery: int | None = None
    charging: bool | None = None
    #: Dove il dispositivo **dichiara** di trovarsi. Non è un ricalcolo: è la
    #: ripetizione del valore che ha già stabilito con la sua macchina a stati,
    #: e serve perché la piattaforma tiene lo stato in memoria e un suo riavvio
    #: lo dimentica. `null` è un valore — «non lo so» — mentre il campo assente
    #: significa «questo dispositivo non parla di posizioni»: sono due cose
    #: diverse, e si distinguono con `model_fields_set`.
    location: str | None = None


class ContinueRequest(BaseModel):
    """
    Come è finita un'azione (§6).

    In fase 1 la piattaforma si limita a registrarlo. È però il meccanismo su
    cui poggeranno le sequenze di fase 2 — un'azione, il suo esito, l'azione
    successiva — e solo la piattaforma ha il contesto per decidere se riprovare,
    saltare una tappa o avvisare qualcuno quando la navigazione fallisce. Che
    fallisca è la norma: nelle prove il robot si è fermato per un ostacolo al
    suolo prima di arrivare in bagno.
    """
    device_id: str
    action_id: str
    status: str  # success | failed | aborted | timeout
    detail: str = ""
    session_id: str | None = None

    # Solo `ask` la porta: è la prima azione il cui esito trasporta un dato
    # invece del solo riuscito/fallito. Sta in un campo suo e non dentro
    # `detail` perché `detail` è una riga per gli umani, mentre questa la
    # piattaforma la deve poter usare. `None` significa «questa azione non fa
    # domande», che è diverso da «non ha risposto».
    #
    # **E «non ha risposto» non ferma più il piano.** Qui c'era scritto che lo
    # fermava, ed era vero e sbagliato insieme: il robot che aspetta venti
    # secondi senza sentire niente riferisce uno `status` fallito, e trattarlo
    # come un guasto buttava via proprio il ramo `se non_capito:` che esiste
    # per quel caso. Adesso una domanda senza risposta diventa una risposta
    # vuota e il piano prende la terza strada. Il motivo riferito dal
    # dispositivo finisce nell'evento `verdetto`, così un microfono rotto
    # resta distinguibile da una persona zitta.
    risposta: str | None = None
