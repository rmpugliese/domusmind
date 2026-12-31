# DomusMind

**Il cervello della tua casa: gli apparecchi sono le mani, gli strumenti i sensi, la mente la scegli tu.**

Una piattaforma che fa funzionare insieme un robot da compagnia, un telefono
riciclato appeso al muro, tre telecamere e un canale Telegram — e che non sa
cosa sia nessuno di loro.

Non è un prototipo. Gira da mesi in una casa abitata, dove se smette di
funzionare qualcuno se ne accorge subito.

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

## IV — Nove episodi, e cosa è costato impararli

Ogni riga qui sotto è costata una prova sul campo. Nessuna sarebbe emersa da
un ragionamento a tavolino, ed è il motivo per cui questo repository esiste.

**1. Un modello grande lontano batte un modello piccolo vicino.**
GPT-OSS-20B attraverso internet: 6 casi su 6, 0,7 s di media. Qwen3-8B sulla
macchina stessa: 4-5 su 6, 2,3 s. Il viaggio di rete costa molto meno di
quanto costi un modello piccolo — e l'8B **ignora gli `enum` dello schema**,
inventandosi stanze che non esistono.

**2. Sei casi non bastano a dire «stessa accuratezza».**
Avevo concluso che spegnere i token di ragionamento fosse gratis: tre volte
più veloce, nessun errore in più. Il campione però non comprendeva «seguimi»,
che senza ragionamento smette di chiamare la funzione giusta. La misura non
era sbagliata: era **troppo piccola per la conclusione che le avevo fatto
portare**.

**3. «Non succede niente» non è una diagnosi.**
Per mesi ho scritto nei documenti che il robot non sapesse rilevare le
persone. Erano **tre no-op impilati** — distanza a zero, un permesso negato,
un metadata assente — e tutte e tre le chiamate rispondevano «riuscito».
Quando una libreria inghiotte gli errori, l'unica difesa è **rileggere lo
stato** invece di dedurlo dall'assenza di eventi.

**4. Il protocollo prevede una lista, il modello ne manda una sola.**
L'API prevede più chiamate di funzione per turno; misurato, `gpt-oss-20b` ne
restituisce sempre **una**, con e senza il parametro che dovrebbe cambiarlo. A
«vai in cucina e di' che la cena è pronta» tornava solo lo spostamento. La
sequenza va quindi **chiesta come oggetto** — ed è finita per essere la
soluzione migliore: un piano si legge, si mostra, si salva e si riesegue.

**5. Il modello passa argomenti che non esistono.**
A una funzione senza parametri ha passato `location="cucina"`. Innocuo lì, non
in generale. E nel caso opposto — un campo obbligatorio **omesso** — il robot
ha letto un errore di Python ad alta voce. Gli strumenti vanno progettati per
quando il modello sbaglia, non per quando indovina.

**6. Il difetto peggiore non è il robot che sbaglia: è il robot che sbaglia e
lo racconta al contrario.** Tre difetti diversi hanno prodotto lo stesso
sintomo — un fallimento annunciato a voce che non era mai avvenuto. In un
sistema che assiste qualcuno, è la classe di guasti che conta più di tutte.

**7. Il guasto che non lascia traccia.**
Una radio aggiunta alla libreria: la piattaforma la trova, il modello la
chiede correttamente, un apparecchio la suona e l'altro no — **senza alcun
errore, da nessuna parte**. Il certificato era firmato da un'autorità che
l'Android più vecchio non sa validare. Le quattro radio che avevano sempre
funzionato erano tutte in chiaro: l'indizio era lì da mesi, e nessuno lo
aveva letto.

**8. Un piano salvato può diventare falso senza che nessuno lo tocchi.**
Basta rinominare una stanza sulla mappa. Per questo i piani programmati si
rivalidano contro il manifest **a ogni esecuzione**, non solo quando li si
scrive.

**9. Il valore con cui si dice «non farlo» era il peggiore di tutti.**
Mettere a zero il parametro che tiene caldo il modello non spegneva il ciclo:
ne toglieva la pausa, cioè una chiamata dopo l'altra senza respiro. Chiunque
avesse voluto disattivarlo avrebbe ottenuto **l'opposto**.

Le altre quarantaquattro stanno in [DOCUMENTAZIONE.md](DOCUMENTAZIONE.md), insieme a
come si installa e come si aggiunge una capacità.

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
