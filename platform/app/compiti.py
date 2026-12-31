"""
Compiti programmati: decidere se, adesso, c'è qualcosa da far fare a un robot.

Qui non si esegue niente e non si parla con nessuno. C'è solo la domanda «a
quest'ora, per questo dispositivo, cosa è dovuto» — tenuta separata perché è
l'unica parte del sistema che ragiona sul tempo, ed è quella dove gli errori
sono più difficili da vedere e più fastidiosi da subire.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from . import capacita, store

log = logging.getLogger("domusmind.compiti")

# Quanto tardi può ancora partire un compito che avrebbe dovuto partire prima.
#
# Serve perché la piattaforma può essere stata spenta all'ora giusta — è già
# successo, con il computer che si addormentava dopo un minuto. Ma un
# promemoria delle medicine che arriva a mezzogiorno è **peggio di niente**:
# chi lo riceve non ha modo di sapere che era quello delle otto. Passata la
# finestra il compito si salta e si scrive nel registro che è stato saltato.
FINESTRA_RITARDO = timedelta(minutes=15)

# Dopo quanto un compito consegnato e mai concluso torna disponibile.
#
# Il dispositivo può essere morto fra la consegna e l'esecuzione. Senza riarmo
# resterebbe "in corso" per sempre e non partirebbe mai più.
SCADENZA_PRESA = timedelta(minutes=10)

GIORNI = "1234567"  # lunedì … domenica


def _quando_oggi(adesso: datetime, ora: str) -> datetime | None:
    try:
        ore, minuti = (int(pezzo) for pezzo in ora.split(":"))
    except ValueError:
        return None
    return adesso.replace(hour=ore, minute=minuti, second=0, microsecond=0)


def _stesso_giorno(quando: str | None, adesso: datetime) -> bool:
    if not quando:
        return False
    try:
        return datetime.fromisoformat(quando).astimezone().date() == adesso.date()
    except ValueError:
        return False


def dovuto(device_id: str, adesso: datetime | None = None) -> dict[str, Any] | None:
    """
    Il primo compito dovuto adesso per questo dispositivo, o niente.

    Uno alla volta di proposito: se due promemoria cadessero nello stesso
    minuto, farli partire insieme vorrebbe dire un robot che prova ad andare in
    due stanze. Il secondo lo prende il battito dopo, venti secondi più tardi.
    """
    adesso = adesso or datetime.now().astimezone()
    oggi = GIORNI[adesso.weekday()]

    for compito in store.compiti(device_id):
        if not compito["attivo"] or oggi not in compito["giorni"]:
            continue

        previsto = _quando_oggi(adesso, compito["ora"])
        if previsto is None:
            log.warning("compito %s: ora illeggibile %r", compito["id"], compito["ora"])
            continue

        if adesso < previsto:
            continue                                  # non è ancora ora

        if _stesso_giorno(compito["eseguito_il"], adesso):
            continue                                  # già fatto oggi

        if adesso - previsto > FINESTRA_RITARDO:
            # Saltato, e detto: un compito che sparisce in silenzio è il modo
            # più rapido per non accorgersi che lo scheduler non funziona.
            store.segna_compito_concluso(
                compito["id"], adesso.isoformat(), "saltato: troppo tardi"
            )
            log.warning(
                "compito %s «%s» saltato: dovuto alle %s, adesso sono le %s",
                compito["id"], compito["piano_nome"], compito["ora"],
                adesso.strftime("%H:%M"),
            )
            continue

        if compito["preso_il"]:
            try:
                preso = datetime.fromisoformat(compito["preso_il"]).astimezone()
            except ValueError:
                preso = adesso
            if adesso - preso < SCADENZA_PRESA:
                continue                              # consegnato, in corso
            log.warning("compito %s riarmato: consegnato ma mai concluso", compito["id"])
            store.libera_compito(compito["id"])

        return compito

    return None


def passi_del(compito: dict[str, Any]) -> list[dict[str, Any]]:
    return json.loads(compito["piano_passi"])


# ── scrittura dei piani ────────────────────────────────────────────────────

def catalogo() -> dict[str, dict[str, Any]]:
    """
    Tutte le capacità che esistono nel sistema: quelle della piattaforma e
    quelle dichiarate da ciascun dispositivo, per nome.

    Serve a interpretare un piano scritto a mano **mentre lo si scrive**, invece
    di scoprire un errore quando il piano parte. Un dispositivo spento non
    sparisce dal catalogo: il suo manifest resta, ed è quello che conta per
    sapere cosa saprà fare quando tornerà.
    """
    conosciute = {c["name"]: c for c in capacita.tutte()}
    for dispositivo in store.elenco_dispositivi():
        manifest = store.leggi_manifest(dispositivo["device_id"])
        for c in (manifest or {}).get("capabilities", []):
            conosciute.setdefault(c["name"], c)
    return conosciute


#: Le parole che aprono un blocco indentato. Non sono capacità: sono struttura.
APRONO_UN_BLOCCO = ("sempre", "se")

#: `sì` con l'accento è come lo scrive chiunque digiti in italiano; `si` è come
#: sopravvive a una tastiera distratta. Sono lo stesso verdetto.
ALIAS_VERDETTO = {"sì": "si"}


def _un_passo(nome: str, argomento: str, numero: int,
              conosciute: dict[str, dict[str, Any]]) -> tuple[dict[str, Any] | None, str | None]:
    """
    Una riga normale — nome della capacità e, se la vuole, il suo unico
    argomento — controllata contro il catalogo vero.

    **Il nome del parametro si legge dal catalogo**, non si indovina. La prima
    versione lo deduceva da un elenco fisso — `say` vuole `text`, tutto il resto
    `location` — e alla terza capacità con un parametro testuale ha fatto quello
    che era prevedibile: `send_email: guarda questa foto` è finito dentro
    `location`, il piano è stato salvato senza un lamento ed è fallito solo
    quando è partito.
    """
    capacita_nota = conosciute.get(nome)
    if capacita_nota is None:
        return None, f"riga {numero}: nessuno sa fare «{nome}»"

    parametri = capacita_nota.get("parameters", {})
    richiesti = parametri.get("required", [])
    if not richiesti:
        if argomento:
            return None, f"riga {numero}: «{nome}» non vuole argomenti"
        return {"name": nome, "arguments": {}}, None
    if not argomento:
        return None, f"riga {numero}: «{nome}» vuole {richiesti[0]}"

    schema = parametri.get("properties", {}).get(richiesti[0], {})

    # **Il piano è testo, lo schema dice cosa deve diventare.**
    #
    # `apri_cassetto: 1` arriva qui come la stringa "1", ma la capacità dichiara
    # un intero con `enum: [1, 2]`. Senza conversione la stringa non è mai fra i
    # valori ammessi, e una capacità con un parametro numerico **non si potrebbe
    # scrivere in un piano** — che è esattamente cosa è successo la prima volta
    # che ci ho provato.
    valore: Any = argomento
    if schema.get("type") in ("integer", "number"):
        try:
            valore = (int(argomento) if schema["type"] == "integer"
                      else float(argomento))
        except ValueError:
            return None, (f"riga {numero}: «{nome}» vuole un numero, "
                          f"non «{argomento}»")

    # Se la capacità dichiara i valori ammessi, si controllano adesso.
    # `imposta_ambito: pippo` altrimenti si salverebbe senza un lamento e
    # fallirebbe quando parte — che per un passo che cambia il comportamento
    # dell'impianto è il momento peggiore per scoprirlo.
    ammessi = schema.get("enum")
    if ammessi and valore not in ammessi:
        return None, (f"riga {numero}: «{nome}» accetta solo "
                      f"{' o '.join(str(a) for a in ammessi)}, "
                      f"non «{argomento}»")
    return {"name": nome, "arguments": {richiesti[0]: valore}}, None


def _righe_con_rientro(testo: str) -> list[tuple[int, int, str]]:
    """`(numero di riga, rientro, contenuto)` per le righe che dicono qualcosa."""
    righe = []
    for numero, grezza in enumerate(testo.splitlines(), start=1):
        # I tab si contano come otto, come li conta chiunque guardi lo schermo.
        espansa = grezza.expandtabs(8)
        contenuto = espansa.strip()
        if not contenuto or contenuto.startswith("#"):
            continue
        righe.append((numero, len(espansa) - len(espansa.lstrip()), contenuto))
    return righe


def leggi_passi(testo: str) -> tuple[list[dict[str, Any]], str | None]:
    """
    Interpreta un piano scritto a mano. Una riga per passo:

        goto_location: cucina
        say: È ora della medicina
        capture_image
        send_email: guarda questa foto

    …e, dove il piano deve decidere o ripetersi, un blocco indentato:

        sempre:
          goto_location: ingresso
          attendi_persona: 300
          chiedi_si_o_no: Vuoi fare la visita guidata?
          se si:
            say: Benissimo, cominciamo
            goto_location: sala uno
          se no:
            say: Va bene, buona giornata

    Il formato resta volutamente povero. Un editor a caselle sarebbe più guidato
    ma molto più codice, e questo si legge ad alta voce — che conta, visto che il
    progetto va spiegato a degli studenti.

    **La ramificazione si compila via.** Fuori di qui il piano è la stessa lista
    piatta di sempre: `se si:` diventa un passo `_ramo` che dice quanti dei
    successivi scartare se il verdetto non è il suo, e `sempre:` un `_sempre` in
    testa. L'esecutore non impara a saltare all'indietro — continua a togliere
    dalla testa di una coda, e l'unica cosa nuova che sa fare è ricaricarla.
    """
    conosciute = catalogo()
    righe = _righe_con_rientro(testo)
    if not righe:
        return [], "il piano non contiene passi"

    passi, _, motivo = _compila(righe, 0, righe[0][1], conosciute, dentro_se=False)
    if motivo:
        return [], motivo
    if not passi:
        return [], "il piano non contiene passi"

    # «Ricomincia» promette che ci sarà un'altra volta. In un piano che non si
    # ripete non ricomincerebbe niente: finirebbe, e chi l'ha scritto si
    # aspetterebbe il contrario. Meglio rifiutarlo che eseguirlo diverso da come
    # si legge.
    if any(p["name"] == "_ricomincia" for p in passi) and passi[0]["name"] != "_sempre":
        return [], ("«ricomincia» ha senso solo in un piano che si ripete: "
                    "mettilo dentro un blocco «sempre:»")
    return passi, None


def _compila(
    righe: list[tuple[int, int, str]],
    da: int,
    rientro: int,
    conosciute: dict[str, dict[str, Any]],
    dentro_se: bool,
) -> tuple[list[dict[str, Any]], int, str | None]:
    """
    Compila le righe di **un livello** in passi piatti, ricorrendo nei blocchi.

    Restituisce i passi, l'indice della prima riga non consumata e l'errore.

    `dentro_se` serve a una regola sola e importante: un `se` può stare solo
    dove c'è un verdetto da guardare, cioè subito dopo il passo che lo produce o
    dopo un altro `se` dello stesso gruppo. Scritto altrove ramificherebbe su un
    verdetto vecchio — un piano che sembra funzionare e prende la strada
    sbagliata la seconda volta.
    """
    passi: list[dict[str, Any]] = []
    indice = da
    # Il verdetto è «fresco» subito dopo il passo che lo produce; ogni altro
    # passo lo consuma.
    verdetto_disponibile = dentro_se
    visti_in_questo_gruppo: set[str] = set()

    while indice < len(righe):
        numero, rientro_riga, contenuto = righe[indice]
        if rientro_riga < rientro:
            break
        if rientro_riga > rientro:
            return [], indice, (f"riga {numero}: rientro inatteso — questa riga "
                                f"non sta sotto nessun «sempre:» o «se …:»")

        nome, separatore, argomento = contenuto.partition(":")
        nome = nome.strip()
        argomento = argomento.strip()
        if not nome:
            return [], indice, f"riga {numero}: manca il nome dell'azione"

        # ── «ricomincia»: chiude il giro qui ────────────────────────────────
        #
        # Non è una capacità di nessuno — è struttura, come `se` — e per questo
        # non si cerca nel catalogo. Serve a dire «da qui in poi questo giro non
        # ha più senso»: il caso vero è la persona che se ne va a metà visita,
        # e il robot che altrimenti finirebbe il giro parlando a una stanza
        # vuota.
        if nome == "ricomincia":
            if argomento:
                return [], indice, f"riga {numero}: «ricomincia» non vuole argomenti"
            passi.append({"name": "_ricomincia", "arguments": {}})
            verdetto_disponibile = False
            visti_in_questo_gruppo = set()
            indice += 1
            continue

        # ── una riga normale ────────────────────────────────────────────────
        if nome.split()[0] not in APRONO_UN_BLOCCO:
            passo, motivo = _un_passo(nome, argomento, numero, conosciute)
            if motivo:
                return [], indice, motivo
            passi.append(passo)
            # Un passo che chiede qualcosa lascia un verdetto; ogni altro no.
            verdetto_disponibile = _lascia_un_verdetto(nome, conosciute)
            visti_in_questo_gruppo = set()
            indice += 1
            continue

        # ── una riga che apre un blocco ─────────────────────────────────────
        if separatore != ":" or argomento:
            return [], indice, (f"riga {numero}: «{nome}» apre un blocco: "
                                f"scrivi «{nome}:» e indenta le righe sotto")

        corpo_da = indice + 1
        if corpo_da >= len(righe) or righe[corpo_da][1] <= rientro_riga:
            return [], indice, (f"riga {numero}: «{contenuto}» non ha niente "
                                f"sotto — indenta almeno un passo")

        if nome == "sempre":
            if passi or rientro_riga != rientro or dentro_se or indice != da:
                return [], indice, ("riga %d: «sempre:» può stare solo in cima "
                                    "al piano, e da solo" % numero)
            corpo, indice, motivo = _compila(
                righe, corpo_da, righe[corpo_da][1], conosciute, dentro_se=False)
            if motivo:
                return [], indice, motivo
            if indice < len(righe):
                return [], indice, (f"riga {righe[indice][0]}: dopo il blocco di "
                                    f"«sempre:» non ci può essere altro")
            return [{"name": "_sempre", "arguments": {}}] + corpo, indice, None

        # ── se <verdetto>: e i suoi fratelli ────────────────────────────────
        #
        # Il gruppo si raccoglie **tutto insieme** invece di un ramo alla volta,
        # perché ciascun ramo deve sapere quanto pesano quelli dopo di lui.
        if not verdetto_disponibile:
            return [], indice, (f"riga {numero}: «{contenuto.rstrip(':')}» non ha "
                                f"un verdetto da guardare — deve venire subito "
                                f"dopo un passo che fa una domanda o che aspetta")

        gruppo, indice, motivo = _raccogli_il_gruppo(
            righe, indice, rientro, conosciute)
        if motivo:
            return [], indice, motivo
        passi.extend(_emetti_il_gruppo(gruppo))
        # Un gruppo di rami consuma il suo verdetto: quello che segue è un passo
        # normale, non un altro ramo della stessa domanda.
        verdetto_disponibile = False
        visti_in_questo_gruppo = set()

    return passi, indice, None


def _raccogli_il_gruppo(
    righe: list[tuple[int, int, str]],
    da: int,
    rientro: int,
    conosciute: dict[str, dict[str, Any]],
) -> tuple[list[tuple[str, list[dict[str, Any]]]], int, str | None]:
    """Tutti i `se …:` consecutivi allo stesso livello, con i loro corpi."""
    gruppo: list[tuple[str, list[dict[str, Any]]]] = []
    visti: set[str] = set()
    indice = da

    while indice < len(righe):
        numero, rientro_riga, contenuto = righe[indice]
        if rientro_riga != rientro or not contenuto.startswith("se "):
            break

        nome, separatore, argomento = contenuto.partition(":")
        if separatore != ":" or argomento.strip():
            return [], indice, (f"riga {numero}: «se» apre un blocco: scrivi "
                                f"«se <verdetto>:» e indenta le righe sotto")

        pezzi = nome.split()
        if len(pezzi) != 2:
            return [], indice, (f"riga {numero}: scrivi «se» seguito da un solo "
                                f"verdetto fra {_elenco(capacita.VERDETTI)}")
        verdetto = ALIAS_VERDETTO.get(pezzi[1], pezzi[1])
        if verdetto not in capacita.VERDETTI:
            return [], indice, (f"riga {numero}: «{pezzi[1]}» non è un verdetto: "
                                f"usa {_elenco(capacita.VERDETTI)}")
        if verdetto in visti:
            return [], indice, (f"riga {numero}: «se {pezzi[1]}» compare due "
                                f"volte sulla stessa domanda")

        corpo_da = indice + 1
        if corpo_da >= len(righe) or righe[corpo_da][1] <= rientro_riga:
            return [], indice, (f"riga {numero}: «{contenuto}» non ha niente "
                                f"sotto — indenta almeno un passo")

        corpo, indice, motivo = _compila(
            righe, corpo_da, righe[corpo_da][1], conosciute, dentro_se=True)
        if motivo:
            return [], indice, motivo

        gruppo.append((verdetto, corpo))
        visti.add(verdetto)

    return gruppo, indice, None


def _emetti_il_gruppo(
    gruppo: list[tuple[str, list[dict[str, Any]]]],
) -> list[dict[str, Any]]:
    """
    Da un gruppo di rami alla lista piatta. **Preso un ramo, i fratelli non si
    guardano più.**

    È la semantica che chiunque si aspetta da `se … se … se …`, e senza di essa
    il linguaggio ha un difetto che si vede solo in mezzo a una visita: una
    domanda annidata dentro un ramo **sovrascrive il verdetto**, e il `se no`
    della domanda esterna, incontrato più avanti, scatta sulla risposta
    sbagliata. Nel piano della visita guidata voleva dire dire «va bene, buona
    giornata» subito dopo aver detto «grazie della visita, arrivederci».
    """
    # Quanto pesa ciascun ramo, chiusura compresa: `_ramo` + corpo + l'eventuale
    # `_salta` che manda oltre i fratelli.
    ultimo = len(gruppo) - 1
    pesi = [1 + len(corpo) + (0 if i == ultimo else 1)
            for i, (_, corpo) in enumerate(gruppo)]

    passi: list[dict[str, Any]] = []
    for i, (verdetto, corpo) in enumerate(gruppo):
        oltre_i_fratelli = sum(pesi[i + 1:])
        # Se il verdetto non è questo si scarta il corpo **e la sua chiusura**.
        passi.append({
            "name": "_ramo",
            "arguments": {"verdetto": verdetto,
                          "salta": len(corpo) + (0 if i == ultimo else 1)},
        })
        passi.extend(corpo)
        if i != ultimo:
            passi.append({"name": "_salta",
                          "arguments": {"quanti": oltre_i_fratelli}})
    return passi


def verdetti_di(nome: str) -> tuple[str, ...]:
    """
    I verdetti che questo passo può lasciare dietro di sé, se ne lascia.

    **Si legge dal catalogo, non da un elenco scritto a mano.** Li dichiara la
    capacità — `chiedi_si_o_no` in piattaforma, `attendi_persona` nel manifest
    del robot — così una capacità nuova che sa rispondere sì o no non richiede
    di tornare a modificare né il compilatore né l'esecutore.

    Cercarli fra le sole capacità della piattaforma era il difetto della prima
    versione: `attendi_persona` è del robot, il suo verdetto non veniva visto, e
    il `se si` della domanda dopo lo confrontava con la parola sbagliata. La
    visita non partiva mai e nessuno diceva perché.
    """
    return tuple((catalogo().get(nome) or {}).get("verdetti", ()))


def _lascia_un_verdetto(nome: str, conosciute: dict[str, dict[str, Any]]) -> bool:
    return bool((conosciute.get(nome) or {}).get("verdetti"))


def _elenco(valori) -> str:
    return ", ".join(str(v) for v in valori)


def espandi_riscritte(
    passi: list[dict[str, Any]],
    partenza: str | None,
) -> tuple[list[dict[str, Any]], str | None]:
    """
    Trasforma i passi che la piattaforma riscrive in passi del dispositivo.

    Oggi ce n'è uno solo: `torna_indietro` diventa `goto_location` con la
    stanza da cui il piano è partito. Si fa **qui e non a esecuzione**, prima
    della validazione contro il manifest, perché al robot deve arrivare una
    capacità che dichiara di avere: `torna_indietro` non è nel suo manifest e
    verrebbe rifiutato.

    Se la stanza di partenza non si sa — il robot era in corridoio, o si era
    appena riavviato — **il piano fallisce e lo dice**. Ripiegare sulla base di
    ricarica sarebbe inventare una destinazione: «torna dov'eri» e «vai alla
    base» sono due ordini diversi, e il secondo nessuno l'ha dato.
    """
    espansi = []
    for passo in passi:
        if passo["name"] != "torna_indietro":
            espansi.append(passo)
            continue
        if not partenza:
            return [], ("«torna_indietro» non sa dove tornare: "
                        "quando il piano è partito la posizione era ignota")
        espansi.append({"name": "goto_location", "arguments": {"location": partenza}})
    return espansi, None


# ── chi può eseguire un piano ──────────────────────────────────────────────

def per_il_dispositivo(passi: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Il piano come lo vedrà il dispositivo: solo i passi che arrivano a lui, con
    il nome che hanno nel suo manifest.

    Tre cose spariscono, per tre ragioni diverse. I passi di **controllo** non
    li esegue nessuno. Quelli della **piattaforma** li fa chi sta in mezzo, e un
    piano fatto solo di quelli può essere associato a chiunque. Quelli
    **riscritti** cambiano nome: `chiedi_si_o_no` è una `ask`, e chiedere a un
    manifest se conosce «chiedi_si_o_no» darebbe sempre no — cioè nessun
    dispositivo potrebbe mai eseguire un piano che fa domande.
    """
    verso_il_dispositivo = []
    for passo in passi:
        nome = passo["name"]
        if capacita.e_di_controllo(nome):
            continue
        diventa = capacita.si_riscrive_in(nome)
        if diventa is not None:
            verso_il_dispositivo.append({"name": diventa,
                                         "arguments": passo.get("arguments", {})})
            continue
        if capacita.e_della_piattaforma(nome):
            continue
        verso_il_dispositivo.append(passo)
    return verso_il_dispositivo


def capacita_richieste(passi: list[dict[str, Any]]) -> set[str]:
    """
    Le capacità che un **dispositivo** deve avere per eseguire questi passi.

    I passi della piattaforma non contano: `send_email` lo sa fare chi sta in
    mezzo, non il robot, e un piano che ne è fatto solo può essere associato a
    chiunque.
    """
    return {passo["name"] for passo in per_il_dispositivo(passi)}


def puo_eseguire(device_id: str, passi: list[dict[str, Any]]) -> bool:
    """
    Non basta che sappia fare quelle azioni: deve saperle fare **con quegli
    argomenti**.

    Con un robot solo la differenza non si vedeva. Con due, ciascuno ha la
    **sua mappa**: un piano che dice `goto_location: cucina` è eseguibile dal
    robot che ha la cucina sulla mappa e non dall'altro, anche se tutti e due
    dichiarano `goto_location`. Controllare i soli nomi lo avrebbe offerto a
    entrambi, e il secondo sarebbe fallito quando parte — cioè alle tre di
    notte, nella colonna esito che nessuno guarda.

    Si riusa la validazione dell'esecuzione, che sa già espandere il contesto e
    controllare i valori ammessi: una regola sola in due momenti diversi.
    """
    from . import agent  # importato qui: `agent` usa `capacita`, che usa questo

    manifest = store.leggi_manifest(device_id)
    if manifest is None:
        return False
    _, motivo = agent.valida_passi_salvati(passi, manifest)
    return motivo is None


def esecutori(passi: list[dict[str, Any]],
              dispositivi: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """
    I dispositivi che possono eseguire questi passi, adesso.

    **Il controllo esisteva già, ma nel momento sbagliato.** Un piano con
    `goto_location` programmato su una telecamera veniva rifiutato alle tre di
    notte, quando parte: la piattaforma rivalida contro il manifest, scrive
    «non eseguibile» nella colonna esito e si ferma. Corretto per la macchina e
    inutile per una persona — nessuno guarda quella colonna alle tre di notte.

    Questa funzione porta lo stesso controllo **dove qualcuno può ancora
    rimediare**: nel momento in cui si sceglie. La rivalidazione all'esecuzione
    resta dov'è, perché un manifest cambia e il controllo di ieri non vale per
    stasera.
    """
    elenco = dispositivi if dispositivi is not None else store.elenco_dispositivi()
    return [d for d in elenco if puo_eseguire(d["device_id"], passi)]


def scrivi_passi(passi: list[dict[str, Any]]) -> str:
    """
    Il verso opposto, per rimostrare un piano salvato nell'editor.

    Deve tornare **esattamente** il testo che `leggi_passi` ha compilato, o
    riaprire un piano per cambiargli una parola lo riscriverebbe diverso da
    com'era. I passi di controllo tornano a essere quello che erano prima della
    compilazione: rientri e righe `se`.
    """
    righe: list[str] = []
    # Per ogni blocco aperto, la riga oltre la quale si richiude.
    chiusure: list[int] = []
    livello = 0

    for indice, passo in enumerate(passi):
        while chiusure and indice >= chiusure[-1]:
            chiusure.pop()
            livello -= 1

        nome = passo["name"]
        argomenti = passo.get("arguments", {})

        if nome == "_sempre":
            righe.append("sempre:")
            livello += 1
            # Tutto il resto sta dentro.
            chiusure.append(len(passi))
            continue

        if nome == "_ramo":
            righe.append("  " * livello + f"se {argomenti['verdetto']}:")
            livello += 1
            # Il corpo finisce prima della chiusura, che non si riscrive: nel
            # testo è implicita nel fatto che i rami sono scritti in fila.
            fine = indice + 1 + argomenti["salta"]
            chiusure.append(fine - 1 if _e_una_chiusura(passi, fine - 1) else fine)
            continue

        if nome == "_salta":
            continue

        if nome == "_ricomincia":
            righe.append("  " * livello + "ricomincia")
            continue

        valori = list(argomenti.values())
        corpo = f"{nome}: {valori[0]}" if valori else nome
        righe.append("  " * livello + corpo)

    return "\n".join(righe)


def _e_una_chiusura(passi: list[dict[str, Any]], indice: int) -> bool:
    return 0 <= indice < len(passi) and passi[indice]["name"] == "_salta"
