"""
Il pacchetto della piattaforma.

**Carica il `.env` prima di qualunque sottomodulo**, e non è una sottigliezza di
stile: è la correzione di un difetto che ha mentito per settimane.

`main.py` chiamava `ambiente.carica()` alla riga 55, sotto un commento che
diceva «prima di qualunque altra cosa». Ma alla riga 34 c'era già
`from . import agent`, e `agent.py` legge `DOMUSMIND_LLM_URL`, `_MODEL` e
`_KEY` **a livello di modulo**, cioè all'import. Quando `carica()` arrivava,
quei tre valori erano già stati decisi dai predefiniti.

Il motivo per cui nessuno se n'è accorto è il peggiore possibile: il valore
predefinito è `http://127.0.0.1:1234/v1`, e sulla macchina di sviluppo **è
quello giusto**. La piattaforma ha continuato a funzionare parlando con LM
Studio in locale mentre il `.env` diceva di usare un gateway remoto, e nessun
messaggio di errore ha mai segnalato la differenza. È emerso solo alla prima
installazione su un'altra macchina, dove quel predefinito non trova niente.

(Le credenziali della posta scampavano al difetto per caso: `posta.py` le legge
al momento di spedire, non all'import. Lo stesso errore, due esiti diversi a
seconda di *quando* ciascun modulo guarda l'ambiente — che è esattamente la
ragione per cui il caricamento non può stare in un punto qualsiasi.)

Da qui l'ambiente è pronto **prima che qualsiasi sottomodulo esista**, per ogni
strada d'accesso: la piattaforma, i test, gli strumenti in `tools/`, e qualunque
script che faccia `from app import ...`.
"""

from . import ambiente

ambiente.carica()
