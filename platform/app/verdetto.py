"""
Da una frase detta a voce a un sì, un no, o un «non ho capito».

**Non lo fa il modello, e non è per risparmiare tempo.** Un giro dal modello
costa qualche secondo proprio nel punto in cui una persona sta aspettando in
piedi una risposta, e soprattutto darebbe un verdetto che nessuno può prevedere
né provare: «forse» diventerebbe sì un giorno e no un altro, a seconda di come
gira. Qui il verdetto è una funzione pura di una lista di parole — si legge, si
prova, e quando sbaglia si aggiunge la parola che mancava.

**Il terzo esito è la ragione per cui questo file esiste.** Con due soli valori
bisognerebbe scegliere cosa fare di «boh»: contarlo come no vuol dire mandare
via chi era solo indeciso, contarlo come sì vuol dire trascinare in giro chi non
aveva capito la domanda. `non_capito` non è un fallimento — è la risposta che
fa ripetere la domanda.
"""

from __future__ import annotations

import re
import unicodedata

SI = "si"
NO = "no"
NON_CAPITO = "non_capito"

#: Le frasi che valgono sì. Si confrontano **per parole intere**, non per
#: sottostringa: `«no» in «adesso no»` è vero due volte per motivi diversi, e
#: cercare pezzi dentro le parole è il modo di far dire sì a «non mi va».
AFFERMATIVE = {
    "si", "sisi", "certo", "certamente", "volentieri", "ok", "okay", "va bene",
    "vabbè", "d'accordo", "daccordo", "perché no", "perche no", "assolutamente",
    "sicuro", "sicuramente", "magari", "mi piacerebbe", "con piacere", "yes",
    "esatto", "giusto", "affermativo", "andiamo", "partiamo", "procedi",
    "vai", "dai", "buona idea", "ci sto", "accetto", "come no",
}

#: Le frasi che valgono no. «Magari dopo» sta qui e «magari» da solo sta sopra:
#: sono due cose diverse dette con la stessa parola, ed è il motivo per cui il
#: confronto guarda **la frase intera** prima delle singole parole.
NEGATIVE = {
    "no", "nono", "no grazie", "niente", "non adesso", "adesso no", "non ora",
    "ora no", "magari dopo", "più tardi", "piu tardi", "un'altra volta",
    "un altra volta", "lascia stare", "lascia perdere", "non mi va",
    "preferisco di no", "assolutamente no", "negativo", "nope", "basta",
    "non voglio", "non ho tempo", "devo andare", "sto andando", "un momento",
}

#: Parole che, se compaiono da sole nella frase, decidono anche dentro una
#: risposta lunga. Tenute corte di proposito: più ne metti, più il verdetto
#: diventa una scommessa invece di una lettura.
PAROLE_SI = {"si", "certo", "volentieri", "ok", "okay", "yes", "certamente"}
PAROLE_NO = {"no", "nope", "negativo"}

#: Espressioni fatte in cui una parola di no vuol dire sì.
#:
#: Tenute separate dalle liste di sopra e volutamente pochissime: sono **modi di
#: dire**, non un tentativo di capire la lingua. «Perché no» è un sì in italiano
#: come «why not» in inglese, e senza questa riga «ma sì, perché no» avrebbe un
#: sì e un no nella stessa frase e finirebbe a farsi ridomandare.
#:
#: La riga che non c'è, e la ragione per cui non c'è: «no, certo che vengo» è
#: anch'esso un sì, ma non è un'espressione fatta — è una virgola che cambia
#: tutto, e riconoscerla vorrebbe dire cominciare ad analizzare la frase. Lì la
#: risposta giusta è ridomandare: costa dieci secondi, mentre indovinare male
#: costa una visita guidata fatta a chi non la voleva.
IDIOMI_AFFERMATIVI = ("perche no", "come no")

#: La negazione ribalta la frase e va guardata **prima** delle parole singole.
#: «non mi interessa» contiene una parola di nessuno dei due insiemi, ma «non
#: ho voglia» e «non direi» sono no, e senza questa riga finirebbero in
#: `non_capito` — facendo ripetere la domanda a chi aveva risposto benissimo.
NEGAZIONI = ("non ", "no, ", "nemmeno", "neanche", "manco ")


def _normalizza(frase: str) -> str:
    """
    Minuscolo, senza accenti, senza punteggiatura, spazi singoli.

    Gli accenti via perché il riconoscimento vocale li mette e li toglie a caso:
    «sì» e «si» arrivano tutti e due, e sono la stessa parola detta.
    """
    senza_accenti = "".join(
        c for c in unicodedata.normalize("NFD", frase.lower())
        if unicodedata.category(c) != "Mn"
    )
    # L'apostrofo resta: «d'accordo» e «un'altra volta» lo contengono.
    pulita = re.sub(r"[^a-z0-9'\s]", " ", senza_accenti)
    return " ".join(pulita.split())


def leggi(frase: str | None) -> str:
    """
    Il verdetto di una risposta parlata.

    L'ordine dei controlli non è casuale, ed è tutto il contenuto di questa
    funzione:

    1. **la frase intera**, perché «magari dopo» non è «magari»;
    2. **la negazione**, perché ribalta tutto quello che viene dopo;
    3. **le parole singole**, per le risposte lunghe che contengono un sì o un
       no chiaro;
    4. **niente**, che è un verdetto e non un errore.
    """
    pulita = _normalizza(frase or "")
    if not pulita:
        return NON_CAPITO

    if pulita in AFFERMATIVE:
        return SI
    if pulita in NEGATIVE:
        return NO

    # Gli idiomi si tolgono di mezzo prima di contare le parole: «perché no»
    # porta dentro un «no» che non significa no.
    for idioma in IDIOMI_AFFERMATIVI:
        if idioma in pulita:
            pulita = pulita.replace(idioma, "si")

    # Una negazione prima di qualunque altra cosa. «non mi va» e «non direi»
    # non contengono nessuna parola dei due insiemi, e senza questo passaggio
    # farebbero ripetere la domanda a chi aveva risposto chiaramente.
    if any(pulita.startswith(n) or f" {n}" in f" {pulita}" for n in NEGAZIONI):
        return NO

    parole = set(pulita.split())
    si = bool(parole & PAROLE_SI)
    no = bool(parole & PAROLE_NO)
    if si and not no:
        return SI
    if no and not si:
        return NO

    # Sia sì che no nella stessa frase, o nessuno dei due. In tutti e due i casi
    # la cosa onesta è ridomandare.
    return NON_CAPITO
