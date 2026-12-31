"""
Che cosa è successo in un certo intervallo di tempo, in ordine.

**Qui non c'è il modello, e non è un dettaglio di implementazione.** Un
riassunto è una compressione, e una compressione è il posto ideale in cui
inventare: «notte tranquilla» scritto da un modello che non ha guardato i tre
eventi delle 3:40 è precisamente il difetto contro cui è costruito tutto il
resto di questo sistema.

Quindi i fatti li conta la piattaforma — quanti, quando, da chi — e restano
validi anche a modello spento. La lettura in prosa, se qualcuno la vuole,
arriva dopo e **sotto**: aggiunge, non sostituisce.

L'altra metà del problema è il rumore. In sette giorni il registro di casa ha
raccolto 303 cambi di stanza del robot e 144 fra presenze rilevate e perse:
tutto vero, tutto inutile a chi si sveglia e chiede se è successo qualcosa. Che
cosa conta è una scelta editoriale, non tecnica, e per questo si configura
dall'amministrazione invece di essere decisa qui dentro.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from . import store

#: Gli estremi della notte, in ore locali.
#:
#: Le ventitré e le sette perché è la finestra in cui una casa dovrebbe essere
#: ferma: quello che succede lì dentro è la ragione per cui qualcuno chiede un
#: riassunto, e quello che succede fuori lo si è visto succedere.
NOTTE_DA = 23
NOTTE_A = 7

#: I tipi di evento che contano, finché nessuno sceglie diversamente.
#:
#: La lista risponde a **«c'è qualcosa che avrei dovuto sapere?»**, non a «cosa
#: è successo»: fuori restano la posizione del robot, i contatori e i battiti,
#: che sono cronaca del sistema e non della casa.
TIPI_PREDEFINITI = (
    "person_on_floor",
    "person_recovered",
    "person_detected",
    "person_lost",
    "regola_scattata",
    "email_inviata",
    "email_non_inviata",
    "cassetto_comandato_aperto",
    "cassetto_chiuso",
    "risposta_ricevuta",
    "rilevamento_incerto",
    "taratura_fallita",
    "piano_fermato",
)

CHIAVE_TIPI = "cronaca_tipi"


def tipi_scelti() -> tuple[str, ...]:
    """
    I tipi che entrano nella cronaca. Predefiniti finché non si sceglie.

    Una scelta vuota **non** significa «nessuno»: significa che non è mai stata
    fatta, e si torna ai predefiniti. Un elenco vuoto salvato di proposito si
    scrive come tale, ed è l'unico modo di dire «non voglio niente» senza che si
    confonda con «non ho ancora deciso».
    """
    salvato = store.impostazione(CHIAVE_TIPI)
    if salvato is None:
        return TIPI_PREDEFINITI
    return tuple(t for t in salvato.split(",") if t)


def scrivi_tipi_scelti(tipi) -> None:
    store.scrivi_impostazione(CHIAVE_TIPI, ",".join(sorted(set(tipi))))


def tipi_noti() -> list[str]:
    """
    Tutti i tipi di evento che esistono in questo impianto.

    Due sorgenti, e servono entrambe: quelli **già accaduti**, che stanno nel
    registro, e quelli **dichiarati** dai dispositivi nel manifest, che possono
    non essere ancora capitati mai. Offrire solo i primi vorrebbe dire non poter
    scegliere di essere avvisati di una caduta finché non ne è successa una.
    """
    visti = set()
    with store.connessione() as conn:
        for riga in conn.execute("SELECT DISTINCT tipo FROM events"):
            visti.add(riga["tipo"])

    for dispositivo in store.elenco_dispositivi():
        manifest = store.leggi_manifest(dispositivo["device_id"]) or {}
        for evento in manifest.get("events", []):
            nome = evento.get("name") if isinstance(evento, dict) else evento
            if nome:
                visti.add(nome)
    return sorted(visti)


# ── i periodi ──────────────────────────────────────────────────────────────

PERIODI = ("stanotte", "oggi", "ieri", "ultima ora")


def intervallo(periodo: str, adesso: datetime | None = None) -> tuple[datetime, datetime]:
    """
    Da quando a quando, per un periodo detto in parole.

    «Stanotte» ha una sottigliezza che vale la pena scrivere: alle otto del
    mattino vuol dire la notte appena finita, alle tre di notte vuol dire la
    notte in corso fino ad adesso. Chi lo chiede intende sempre «l'ultimo buio»,
    e un intervallo che finisse alle sette di *ieri* risponderebbe alla domanda
    sbagliata.
    """
    adesso = adesso or datetime.now().astimezone()
    mezzanotte = adesso.replace(hour=0, minute=0, second=0, microsecond=0)

    if periodo == "oggi":
        return mezzanotte, adesso
    if periodo == "ieri":
        return mezzanotte - timedelta(days=1), mezzanotte
    if periodo == "ultima ora":
        return adesso - timedelta(hours=1), adesso

    # stanotte
    fine = mezzanotte + timedelta(hours=NOTTE_A)
    if adesso < fine:
        fine = adesso
    return mezzanotte - timedelta(hours=24 - NOTTE_DA), fine


# ── la cronaca ─────────────────────────────────────────────────────────────

@dataclass
class Voce:
    quando: datetime
    dispositivo: str
    tipo: str
    dati: dict[str, Any]


@dataclass
class Cronaca:
    da: datetime
    a: datetime
    periodo: str
    voci: list[Voce] = field(default_factory=list)
    #: Quanti eventi sono stati **esclusi** perché il loro tipo non è fra quelli
    #: scelti. Si dichiara: un riassunto che tace di aver tolto duecento righe
    #: lascia credere che quelle duecento righe non ci fossero.
    esclusi: int = 0

    @property
    def vuota(self) -> bool:
        return not self.voci


def raccogli(
    periodo: str = "stanotte",
    device_id: str | None = None,
    adesso: datetime | None = None,
) -> Cronaca:
    da, a = intervallo(periodo, adesso)
    tipi = set(tipi_scelti())
    nomi = {d["device_id"]: d["name"] for d in store.elenco_dispositivi()}

    cronaca = Cronaca(da=da, a=a, periodo=periodo)
    with store.connessione() as conn:
        righe = conn.execute(
            "SELECT at, device_id, tipo, dati FROM events "
            "WHERE at >= ? AND at < ? ORDER BY id",
            # **In UTC, come sono salvati.** Gli istanti nel registro finiscono
            # con `+00:00`; questi estremi nascono in ora locale e finirebbero
            # con `+02:00`. Il confronto è fra stringhe, e due stringhe ISO con
            # offset diversi si ordinano per come sono scritte, non per
            # l'istante che rappresentano: la prima versione di questa query
            # sbagliava di due ore, e in silenzio — restituiva righe plausibili.
            (da.astimezone(timezone.utc).isoformat(),
             a.astimezone(timezone.utc).isoformat()),
        ).fetchall()

    for riga in righe:
        if device_id and riga["device_id"] != device_id:
            continue
        if riga["tipo"] not in tipi:
            cronaca.esclusi += 1
            continue
        cronaca.voci.append(Voce(
            quando=datetime.fromisoformat(riga["at"]).astimezone(),
            dispositivo=nomi.get(riga["device_id"], riga["device_id"]),
            tipo=riga["tipo"],
            dati=_dati(riga["dati"]),
        ))
    cronaca.voci = _unisci_presenze(cronaca.voci)
    return cronaca


#: Le due facce della stessa notizia: qualcuno c'è, qualcuno non c'è più.
PRESENZA = ("person_detected", "person_lost")

#: Quanto silenzio serve perché due presenze siano due presenze diverse.
#:
#: **La presenza tremola.** Misurato il 28 agosto con una persona ferma a un
#: metro e trenta dal robot: rilevata e persa una dozzina di volte in due
#: minuti. Ogni riga è vera e l'insieme è illeggibile — venti «ha visto
#: qualcuno / non vede più nessuno» seppelliscono l'unica riga che contava.
#:
#: Unirle non è interpretare: è dire lo stesso fatto una volta invece di venti,
#: con quante volte è stato osservato. Chi vuole i singoli eventi li trova nel
#: registro, che non viene toccato.
PAUSA_FRA_PRESENZE_S = 120


def _unisci_presenze(voci: list[Voce]) -> list[Voce]:
    unite: list[Voce] = []
    for voce in voci:
        if voce.tipo not in PRESENZA:
            unite.append(voce)
            continue

        ultima = unite[-1] if unite else None
        vicina = (
            ultima is not None
            and ultima.tipo == "presenza"
            and ultima.dispositivo == voce.dispositivo
            and (voce.quando - ultima.dati["fino_a"]).total_seconds() <= PAUSA_FRA_PRESENZE_S
        )
        if vicina:
            ultima.dati["fino_a"] = voce.quando
            ultima.dati["rilevazioni"] += 1
            continue

        unite.append(Voce(
            quando=voce.quando,
            dispositivo=voce.dispositivo,
            tipo="presenza",
            dati={"fino_a": voce.quando, "rilevazioni": 1},
        ))
    return unite


def _dati(grezzi: str | None) -> dict[str, Any]:
    try:
        return json.loads(grezzi) if grezzi else {}
    except (json.JSONDecodeError, TypeError):
        return {}


# ── come si legge ──────────────────────────────────────────────────────────

#: Come si dice in italiano ciascun tipo di evento.
#:
#: I nomi tecnici stanno bene nel registro e non in un messaggio che qualcuno
#: legge al risveglio. Quello che manca da questo elenco compare col suo nome
#: tecnico: meglio una parola brutta di una parola inventata.
IN_ITALIANO = {
    "presenza": "qualcuno davanti",
    "person_detected": "ha visto qualcuno",
    "person_lost": "non vede più nessuno",
    "person_on_floor": "segnala una persona a terra",
    "person_recovered": "la persona a terra si è rialzata",
    "regola_scattata": "una regola è scattata",
    "email_inviata": "email inviata",
    "email_non_inviata": "email NON inviata",
    "cassetto_comandato_aperto": "cassetto aperto",
    "cassetto_chiuso": "cassetto chiuso",
    "risposta_ricevuta": "qualcuno ha risposto",
    "rilevamento_incerto": "rilevamento incerto: la telecamera vedeva a singhiozzo",
    "taratura_fallita": "taratura del pavimento fallita",
    "piano_fermato": "un piano è stato fermato",
}


def in_parole(cronaca: Cronaca) -> str:
    """
    La cronaca come testo, **senza modello**.

    È questa la cosa che viene mandata per email e detta a voce quando il
    modello non c'è: deve reggere da sola.
    """
    testa = f"{cronaca.periodo.capitalize()}, {_quando(cronaca.da, cronaca.a)}"

    if cronaca.vuota:
        coda = (f"\n\n({cronaca.esclusi} eventi di servizio non elencati)"
                if cronaca.esclusi else "")
        return f"{testa}\n\nNessun evento da segnalare.{coda}"

    righe = [
        f"  {v.quando.strftime('%H:%M')}  {v.dispositivo}: "
        f"{IN_ITALIANO.get(v.tipo, v.tipo)}{_dettaglio(v)}"
        for v in cronaca.voci
    ]
    conta = f"\n\n{len(cronaca.voci)} eventi"
    if cronaca.esclusi:
        conta += f", più {cronaca.esclusi} di servizio non elencati"
    return testa + "\n\n" + "\n".join(righe) + conta


#: Come si nomina un periodo dentro una frase parlata.
#:
#: «Ultima ora» da sola non sta in piedi in italiano, e le altre vogliono
#: l'iniziale maiuscola. Quattro parole scritte a mano valgono più di una regola
#: che indovina.
IN_UNA_FRASE = {
    "stanotte": "Stanotte",
    "oggi": "Oggi",
    "ieri": "Ieri",
    "ultima ora": "Nell'ultima ora",
}


def niente_da_dire(cronaca: Cronaca) -> str:
    """
    La frase per una cronaca vuota, da pronunciare così com'è.

    **Qui il modello non serve, e fa danno.** Interrogato su una notte senza
    eventi ha risposto «non è stato registrato alcun evento» — che è falso:
    eventi ne erano stati registrati sette, semplicemente nessuno di quelli che
    contano. Aveva compresso via l'unica parte che rendeva vera la frase.
    Quando non c'è niente da raccontare non c'è niente da far raccontare a
    qualcuno: si dicono i fatti, che sono due righe.

    Il conteggio degli eventi di servizio resta perché è la differenza fra «non
    è successo niente» e «non è successo niente **che ti riguardi**»: la seconda
    è quella vera, e dice anche che il sistema era vivo e stava guardando.
    """
    quando = IN_UNA_FRASE.get(cronaca.periodo, cronaca.periodo.capitalize())
    frase = f"{quando} non è successo niente da segnalare."
    if cronaca.esclusi:
        frase += (f" Il sistema ha registrato {cronaca.esclusi} eventi di "
                  f"servizio, che non riguardano quello che succede in casa.")
    return frase


def _quando(da: datetime, a: datetime) -> str:
    """
    L'intervallo detto in modo che si capisca.

    Le sole ore bastano finché l'intervallo sta dentro una giornata. «Ieri» va
    da mezzanotte a mezzanotte, e la prima versione lo scriveva «dalle 00:00
    alle 00:00» — vero e illeggibile. Quando si attraversa un giorno, il giorno
    si dice.
    """
    if da.date() == a.date():
        return (f"{da.strftime('%d/%m')} "
                f"dalle {da.strftime('%H:%M')} alle {a.strftime('%H:%M')}")
    return (f"dalle {da.strftime('%H:%M')} del {da.strftime('%d/%m')} "
            f"alle {a.strftime('%H:%M')} del {a.strftime('%d/%m')}")


def _dettaglio(voce: Voce) -> str:
    """Il poco che aggiunge qualcosa, e niente altro."""
    dati = voce.dati
    if voce.tipo == "presenza":
        durata = (dati["fino_a"] - voce.quando).total_seconds()
        quante = dati["rilevazioni"]
        if durata < 30 and quante == 1:
            return ""
        return (f" fino alle {dati['fino_a'].strftime('%H:%M')}"
                f" ({quante} rilevazioni)")
    if voce.tipo == "person_lost" and "durata_s" in dati:
        return f" (dopo {_durata(dati['durata_s'])})"
    if voce.tipo == "person_on_floor":
        pezzi = []
        if "quota" in dati:
            pezzi.append(f"{round(dati['quota'] * 100)}% delle immagini")
        if "campioni" in dati:
            pezzi.append(f"{dati['campioni']} osservazioni")
        return f" ({', '.join(pezzi)})" if pezzi else ""
    if voce.tipo == "regola_scattata" and dati.get("regola"):
        return f" — «{dati['regola']}»"
    if voce.tipo == "risposta_ricevuta" and dati.get("testo"):
        return f" — «{dati['testo'][:60]}»"
    if voce.tipo == "cassetto_comandato_aperto" and dati.get("cassetto"):
        return f" — numero {dati['cassetto']}"
    return ""


def _durata(secondi: float) -> str:
    secondi = int(secondi)
    if secondi < 60:
        return f"{secondi} s"
    minuti = secondi // 60
    if minuti < 60:
        return f"{minuti} min"
    return f"{minuti // 60} h {minuti % 60:02d} min"
