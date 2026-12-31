# DomusMind

**Il cervello della tua casa: gli apparecchi sono le mani, gli strumenti i sensi, la mente la scegli tu.**

Una piattaforma che fa funzionare insieme un robot da compagnia, un telefono
riciclato appeso al muro, tre telecamere e un canale Telegram — e che non sa
cosa sia nessuno di loro.

Non è un prototipo. Gira da mesi in una casa abitata, dove se smette di
funzionare qualcuno se ne accorge subito.

![L'architettura di DomusMind: la mente, la piattaforma, le mani e i sensi](docs/architettura.svg)

---

## I — L'architettura: la piattaforma non sa cosa sia un robot

Da nessuna parte, nel codice del server, è scritto cos'è un robot.

Un apparecchio si presenta, dichiara in un **manifest** cosa sa fare, e da
quel momento quelle capacità stanno davanti al modello come stanno quelle di
tutti gli altri. Il tipo di dispositivo è una stringa libera: `robot.temi`,
`camera.oakd`, `chat.telegram`, `totem.android`. La piattaforma non li
riconosce e non deve.

Sembra un dettaglio di stile. Ecco cosa produce:

> Un Samsung A34 dismesso è diventato un apparecchio di casa — risponde al
> nome, ascolta, parla, suona, fotografa, mette timer — in **due giorni**,
> con **zero righe cambiate sul server**. Dodici capacità dichiarate, e la
> piattaforma ha cominciato a usarle senza sapere di avere a che fare con un
> telefono.

Lo stesso vale in senso opposto: gli **strumenti** — meteo, farmacie di
turno, lista della spesa, ricerca sul web — sono processi separati che
parlano il protocollo MCP. Se ne aggiunge uno, il modello lo trova. Non si
tocca nient'altro.

Mani che agiscono, sensi che portano notizie del mondo, una mente che decide.
Tre strati che non si conoscono fra loro, ed è per questo che si possono
cambiare uno alla volta.

---

## II — L'intelligenza è tua

```python
BASE_URL = os.environ.get("DOMUSMIND_LLM_URL",   "http://127.0.0.1:1234/v1")
MODELLO  = os.environ.get("DOMUSMIND_LLM_MODEL", "openai/gpt-oss-20b")
```

Due variabili d'ambiente. Il valore predefinito è **in casa**: chi clona
questo repository parte con un modello locale senza decidere niente. Da lì si
va dove si vuole — un fornitore europeo conforme all'AI Act, un modello
scelto su OpenRouter, un gateway aziendale, o il computer sotto il televisore.

**Nessuna riga di codice cambia.** Questo sistema ha già parlato con tre
motori diversi.

È l'opposto esatto di un assistente commerciale, dove il modello è loro, non
sai quale sia, e può cambiare sotto di te senza che nessuno te lo dica. Qui la
domanda «chi pensa, a casa mia?» ha una risposta, e la risposta la dài tu.

E la scelta non è ideologica, è misurata. Un modello grande lontano batte un
modello piccolo vicino: GPT-OSS-20B attraverso internet, 6 casi su 6 a 0,7 s
di media; Qwen3-8B sulla macchina stessa, 4-5 su 6 a 2,3 s. Il viaggio di rete
costa molto meno di quanto costi un modello piccolo — e l'8B **ignora gli
`enum` dello schema**, inventandosi stanze che non esistono. «Locale» non è
automaticamente meglio: è una delle opzioni, e va misurata come le altre.

### Sovranità come meccanismo, non come slogan

Dire «i tuoi dati restano tuoi» non costa niente. Queste invece sono tre righe
di codice che lo impongono:

- I **dati di nascita** non escono di casa. Il segno e l'ascendente si
  calcolano sul posto; al modello arrivano solo le parole derivate, mai la
  data.
- Il robot **si rifiuta** di mandare la chiave della piattaforma a un host
  che non è la piattaforma. Un contenuto collegato a un sito esterno viene
  scaricato senza credenziali, sempre.
- La chiave del modello **non compare da nessuna parte**: né nelle pagine di
  amministrazione, né nel registro, né nel manifest. Un segreto che entra in
  una riga di log ha smesso di essere un segreto.

E un fatto che dice più di tutti: l'orchestratore gira su un **Intel i3 del
2013 con quattro giga di RAM**. Tutta l'intelligenza sta altrove, per scelta.
È precisamente la ragione per cui è sostituibile.

---

## III — La casa che sorveglia sé stessa

Due telecamere in giardino, una di profondità in casa, regole che collegano un
evento a un piano d'azione, e gli avvisi che arrivano su Telegram con la
fotografia allegata.

Non è uno scenario da brochure. Questa riga viene dal database:

```
regola_scattata  "Persona in giardino — terrazza"  →  piano "Guarda chi c'è"
telegram_inviato  avviso con la fotografia,  7 secondi dopo
email_inviata     con la fotografia,          8 secondi dopo
```

E una regola che si chiamava «Persona a terra» è davvero scattata, il 14
novembre, collegando la telecamera di profondità al robot.

La telecamera in casa è **di sola presenza**: riconosce che c'è qualcuno, non
chi è e non cosa fa. È una scelta, non un limite tecnico — in casa propria il
confine giusto non è quello che la tecnologia permette.

---

## IV — Il metodo: misurare invece di affermare

In un sistema così non si sbaglia scrivendo codice sbagliato. Si sbaglia
credendo a una cosa ragionevole che non è vera, e accorgendosene mesi dopo.

Per mesi ho scritto nei documenti che il robot non sapesse rilevare le
persone. Erano **tre no-op impilati** — una distanza a zero, un permesso
negato, un metadata assente — e tutte e tre le chiamate rispondevano
«riuscito». Da fuori, una funzione che fallisce in silenzio e una funzione che
non esiste sono indistinguibili. Rileggere lo stato invece di dedurlo
dall'assenza di eventi è costato cinque minuti, il giorno in cui l'ho fatto.

E una volta avevo concluso, misurando, che spegnere i token di ragionamento
fosse gratis: tre volte più veloce, nessun errore in più. Il campione però non
comprendeva «seguimi», che senza ragionamento smette di chiamare la funzione
giusta. **La misura non era sbagliata: era troppo piccola per la conclusione
che le avevo fatto portare** — e la differenza fra le due cose si vede solo
allargando il campione.

Ne ho annotate **cinquantatré** di questo genere, ognuna con i suoi numeri,
molte delle quali sono io che correggo me stesso.

### → [LEZIONI.md — cinquantatré cose imparate sbagliando](LEZIONI.md)

Se da questo repository doveste leggere una cosa sola, leggete quella. Il
codice lo scrive chiunque; quelle sono costate mesi.

---

## Com'è fatto

| | |
|---|---|
| `platform/` | FastAPI: dispositivi, piani, regole, libreria, conoscenza |
| `android/app/` | l'app del robot — 25 capacità |
| `android/totem/` | il telefono riciclato — 12 capacità, risponde al proprio nome |
| `oakd/` · `ezviz/` | gli agenti delle telecamere |
| `telegram/` | gli avvisi sul telefono |
| `tools/` | i server MCP: meteo, farmacie, spesa, oroscopo, ricerca |

Python e FastAPI sul server, Kotlin sulle due app Android, SQLite, MCP per gli
strumenti. Nessun framework di agenti: il ciclo è scritto a mano, perché
quando sbaglia bisogna poterlo leggere.

---

## Licenza, e la porta accanto

**AGPL-3.0** — vedi [LICENSE](LICENSE) e il perché in [NOTICE.md](NOTICE.md).
In breve: studiatelo, usatelo, modificatelo. Se lo offrite come servizio,
pubblicate le vostre modifiche.

Se invece volete costruirci sopra un prodotto **senza** pubblicare, esiste una
licenza commerciale — è una necessità legittima, e si trova un accordo.

E se volete questa piattaforma **adattata a un'altra casa, a un altro robot o
a un contesto professionale** — un ambulatorio, una struttura ricettiva,
un'azienda — quello è il mestiere che faccio.

**[robypugliese.it](https://robypugliese.it)**
