"""
Cosa è pertinente da dove il robot si trova adesso.

Una domanda sola, fatta su due materie diverse — le note di conoscenza e i
contenuti multimediali — e per questo sta in un posto solo. Entrambi hanno un
campo `dove`; entrambi devono rispondere a «questa cosa, qui, ci sta?».

**La risposta dipende dal tipo di impianto**, non dalla stanza, ed è la sola
ragione per cui esiste [store.AMBITO_LOCALE]:

- in una **casa** una nota della cucina serve anche dal soggiorno — «dove sono
  le medicine?» è una domanda che non ha una stanza. Si mette davanti quello
  che riguarda il posto in cui si è, e non si nasconde niente;
- in un'**esposizione** le schede delle altre postazioni non sono contesto
  utile: sono il modo più diretto perché il robot, davanti a un'auto, risponda
  con i dati di un'altra. Lì si nasconde, e **si dichiara di averlo fatto**.

Quest'ultima parte non è un dettaglio. Un filtro silenzioso produce esattamente
il guasto che questo progetto insegue da mesi: qualcosa che non sa e risponde
lo stesso. Chi filtra deve dire cosa ha tolto.
"""

from __future__ import annotations

from typing import Any

from . import store


def dividi(
    voci: list[dict[str, Any]],
    dove: str | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """
    Separa in tre: quelle **di qui**, quelle **di ovunque**, quelle **altrove**.

    Il taglio è lo stesso per le note e per i contenuti, e la decisione di cosa
    farne dei tre mucchi non è qui: dipende dall'ambito, e la prende chi
    costruisce il prompt o l'elenco dei nomi.

    Il confronto ignora maiuscole e spazi doppi. Il valore arriva da un menu
    costruito sulla mappa, quindi in teoria combacia sempre — ma una mappa
    rifatta con «Cucina» invece di «cucina» renderebbe muta ogni nota della
    cucina, in silenzio, e non vale la pena rischiarlo per un confronto stretto.
    """
    def normale(valore: str | None) -> str:
        return " ".join((valore or "").split()).casefold()

    qui_normale = normale(dove)
    qui, ovunque, altrove = [], [], []
    for voce in voci:
        suo = normale(voce.get("dove"))
        if not suo:
            ovunque.append(voce)
        elif qui_normale and suo == qui_normale:
            qui.append(voce)
        else:
            altrove.append(voce)
    return qui, ovunque, altrove


def visibili(voci: list[dict[str, Any]], dove: str | None) -> list[dict[str, Any]]:
    """
    Quelle che si possono usare adesso, secondo l'ambito configurato.

    In ambito globale sono tutte, riordinate: prima quello che riguarda il
    posto in cui si è. In ambito locale sono solo quelle di qui e quelle senza
    luogo — e se il robot non sa dove si trova, **le legate a un luogo spariscono
    tutte**, che è la risposta giusta: davanti a non si sa cosa, non si parla di
    niente in particolare.
    """
    qui, ovunque, altrove = dividi(voci, dove)
    if store.ambito() == store.AMBITO_LOCALE:
        return qui + ovunque
    return qui + ovunque + altrove
