# DomusMind — documentazione tecnica

> Questo è il manuale: come si installa, come si aggiunge una capacità, come
> si scrive un piano, e tutto quello che abbiamo imparato a spese nostre.
> Per capire **cos'è** e perché, si parte dal [README](README.md).


Piattaforma agentica per **agenti fisici**: robot e telecamere che percepiscono e agiscono, con un unico cervello che capisce, decide e ricorda.

Il primo agente fisico è un **robot temi V2**. Gli si parla, un modello linguistico **che gira in casa** capisce anche le richieste indirette — *"portami dove si dorme"* — e il robot si muove. Se il cervello si spegne, il robot continua a spostarsi fra le stanze e a fermarsi quando glielo dici.

Il secondo è una **telecamera OAK-D**, che esegue i propri modelli a bordo: si accorge di una presenza e riconosce una persona a terra **senza che un solo fotogramma attraversi il cavo**. Da lì il sistema agisce da solo — è già successo una notte alle 5:56, con il robot mandato a guardare e una fotografia via email sessantadue secondi dopo, senza che nessuno avesse chiesto niente.

Poi ci sono **due telecamere da giardino**, che di intelligenza a bordo non ne hanno: trasmettono e basta, e il riconoscimento gira sul computer di casa. Anche i loro fotogrammi non escono — restano sulla rete domestica.

> **Il nome era "RoboBrain"**, ed è stato cambiato per due ragioni. Il marchio era già usato da BAAI e registrato da robominds. E soprattutto **prometteva robot**: i dispositivi di questo sistema sono un robot mobile *e* delle telecamere, e domani potrebbero essere dei sensori — le OAK-D non sono robot. Un nome che descrive metà di quello che c'è è un nome sbagliato.
>
> L'`applicationId` dell'app resta `it.agentifisici.temi`, costruito sull'architettura e non sul nome: cambiarlo significherebbe app nuova sul robot, riaccoppiamento e configurazione persa. Una verifica formale di disponibilità del marchio "DomusMind" resta da fare prima di qualunque uso commerciale.

Documenti: **[SPECIFICHE.md](SPECIFICHE.md)** (cosa fa il sistema e perché) · **[PIANO.md](PIANO.md)** (come è stato costruito, milestone per milestone).

---

## Le due metà

```
   ROBOT (Kotlin, Android 6)                PIATTAFORMA (Python, sul Mac)
   ──────────────────────────               ──────────────────────────────
   wake word → ASR                          agente → LLM locale
        │                                        │
        ├─ fast-path locale ─── stop, vai a X    ├─ registro dispositivi
        │   (mai in rete)                        ├─ manifest → tool
        │                                        └─ validazione azioni
        └─ tutto il resto ──── HTTP ────────────▶
```

Il robot **non contiene intelligenza**: dichiara cosa sa fare, esegue, riferisce l'esito. Tutto il ragionamento sta sulla piattaforma. Aggiungere un secondo robot o una telecamera non richiede di riscrivere logica.

L'unica eccezione è il **fast-path locale**: fermarsi e andare in una stanza nota si decidono sul robot, senza rete. Non è ottimizzazione — è la ragione per cui *"fermati"* funziona anche a server spento.

---

## Farlo partire

**Serve:** JDK 21, Android SDK, Python 3.11, e un modello che parli il protocollo di OpenAI — tipicamente [LM Studio](https://lmstudio.ai) con `openai/gpt-oss-20b` caricato, ma non per forza su questa macchina.

Per gli avvisi via email, un file **`.env`** nella radice del progetto:

```
GMAIL_ADDRESS=casella-del-sistema@gmail.com
GMAIL_APP_PASSWORD=xxxxxxxxxxxxxxxx
```

Una **password per app**, non quella dell'account, e una casella dedicata al sistema: se un giorno finisce dove non deve, non è la tua posta. Il file **non va in nessun repository**. Il destinatario invece si configura dall'amministrazione — quello si cambia spesso e non è un segreto.

Nello stesso file va il comune di casa, che serve a rispondere a «c'è una farmacia aperta?» e «che tempo fa domani?» senza che nessuno dica dove:

```
CASA_COMUNE=Nome-Del-Tuo-Comune
FARMACIE_QUANTE=3           # quante farmacie riportarne
FARMACIE_CACHE_ORE=1        # per quanto vale una lettura
FARMACIE_TIMEOUT_S=6        # oltre, si ammette di non saperlo
METEO_CACHE_MINUTI=30
```

### Dove sta il modello

Senza dire niente, la piattaforma cerca LM Studio su questa macchina. Nello stesso `.env` si può mandare altrove:

```
DOMUSMIND_LLM_URL=https://il-tuo-gateway/v1   # predefinito: http://127.0.0.1:1234/v1
DOMUSMIND_LLM_MODEL=NOME-DEL-MODELLO          # predefinito: openai/gpt-oss-20b
DOMUSMIND_LLM_KEY=...                         # predefinito: «local», che LM Studio ignora
DOMUSMIND_LLM_TIMEOUT=20                      # il robot rinuncia dopo 8 s
DOMUSMIND_LLM_KEEPALIVE=240                   # 0 lo spegne
```

Si leggono **una volta all'avvio**: dopo averle cambiate serve `./domusmind.sh riavvia piattaforma`. Quale modello sia davvero in uso lo dice la pagina Impostazioni dell'amministrazione, ed è il primo posto da guardare quando una dimostrazione non parte.

**Mandare il modello fuori casa ha un prezzo, e va detto:** ogni frase pronunciata esce dalla rete locale. È la cosa che questo sistema non fa — tenere tutto in casa è il suo argomento principale — quindi è una scelta da prendere sapendola, non una configurazione come le altre.

`DOMUSMIND_LLM_KEEPALIVE` esiste perché LM Studio libera la memoria dopo un po' di inattività, e la prima frase dopo la pausa supera il timeout del robot. Contro un modello remoto quel motivo non vale: lì `0` lo spegne.

Poi tutto si accende e si spegne da un posto solo:

```bash
./domusmind.sh avvia     # piattaforma e agenti dei dispositivi
./domusmind.sh stato     # chi è vivo, da quanto, e se il modello risponde
./domusmind.sh log ezviz
./domusmind.sh ferma
```

I server MCP non compaiono perché li gestisce la piattaforma; LM Studio nemmeno, perché è un'applicazione con la sua finestra — ma `avvia` controlla che risponda e lo dice se non lo fa.

A mano, pezzo per pezzo:

```bash
# 1 — il modello
~/.cache/lm-studio/bin/lms server start

# 2 — la piattaforma
cd platform
python3 -m pip install -r requirements.txt
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

```bash
# 3 — il secondo dispositivo (facoltativo), la prima volta con un codice
python3 oakd/agente.py --endpoint http://<ip-del-mac>:8000 --codice XXXXXX
# dalla seconda in poi basta
python3 oakd/agente.py
```

`--host 0.0.0.0` non è facoltativo: il robot deve raggiungere il Mac dalla LAN.

Al primo avvio la piattaforma stampa **due cose, una volta sola**: la password dell'amministratore e un codice di accoppiamento **valido 24 ore**. Annotale. Se il codice scade prima che tu abbia accoppiato tutto, se ne emette un altro dalla pagina **Accoppiamento** — non c'è nulla da recuperare.

Poi apri **`http://<ip-del-mac>:8000/`** — l'indirizzo esatto lo stampa la piattaforma all'avvio.

| Pagina | Cosa c'è |
|---|---|
| **Panoramica** | quanti dispositivi, quante capacità, stato del modello, ultime interazioni |
| **Dispositivi** | l'elenco; da lì si entra nella scheda di ciascuno |
| *scheda dispositivo* | capacità con categoria e parametri, **posizioni sulla mappa con i loro alias**, stato ed eventi dichiarati, manifest completo, revoca della chiave |
| **Attività** | cosa è stato detto al robot e cosa ha risposto |
| **Immagini** | le fotografie, raggruppate per dispositivo, eliminabili una a una |
| **Conoscenza** | quello che il robot deve sapere di questa casa |
| **Programmazione** | i piani salvati e a che ora il robot li esegue da solo |
| **Accoppiamento** | il codice, con le istruzioni per il robot |
| **Impostazioni** | password, versione, modello in uso |

```bash
# 3 — l'app sul robot
cd android
./gradlew :app:assembleDebug
adb connect <ip-del-robot>:5555
adb install -r -g app/build/outputs/apk/debug/app-debug.apk
```

Sul robot: tocco prolungato sulla striscia in alto → configurazione → indirizzo della piattaforma e codice di accoppiamento.

**Prove:**

```bash
cd android  && ./gradlew :app:testDebugUnitTest      # interpretazione dei comandi
cd platform && python3 -m unittest discover -s tests # validazione dell'agente
cd .         && python3 tools/bench_local_models.py \
                 --base-url http://127.0.0.1:1234/v1 --model openai/gpt-oss-20b
```

L'ultimo è il **banco di prova dei modelli**: manda le vere tool definition del robot con undici frasi italiane realistiche e conta gli errori. Da rilanciare ogni volta che si cambia modello o si aggiunge una capability.

---

## Aggiungere una capability

È l'operazione più frequente, ed è fatta apposta per essere breve. Qui sotto c'è **esattamente come è stata aggiunta `follow_me`**, il robot che segue una persona: i passi qui sotto sono quelli che sono stati fatti davvero, difetto compreso.

Per esercitarsi da soli, la prossima capacità naturale è **`turn_by(gradi)`** — far girare il robot verso chi ha parlato, usando la direzione che arriva insieme alla wake word. Ha un parametro, quindi tocca anche la parte che `follow_me` non tocca.

Sei passi, in ordine.

### 1 · Insegnare l'azione al robot

In [`RobotExecutor.kt`](android/app/src/main/java/it/agentifisici/temi/actions/RobotExecutor.kt) — l'unico punto del programma che muove il robot:

```kotlin
fun seguimi(azioneId: String? = null) {
    log("beWithMe()" + if (azioneId != null) "  [$azioneId]" else "")
    azioneSeguimento = azioneId
    robot.beWithMe()
}
```

Questo è il nocciolo. Nel file c'è qualcosa in più, e vale la pena capire perché:
`seguimi` **non finisce** come un `goTo`. Per il contratto con la piattaforma
(§6) un'azione senza fine resterebbe in sospeso per sempre, quindi si distingue
il *comando* dall'*attività*: l'azione si considera riuscita quando il robot
**comincia** a seguire — lo dice `OnBeWithMeStatusChangedListener` — e da lì in
poi il seguimento è uno stato, non un'azione in corso. Con un timeout, perché
se davanti al robot non c'è nessuno resta a cercare all'infinito.

### 2 · Dichiararla nel manifest

In [`ManifestBuilder.kt`](android/app/src/main/java/it/agentifisici/temi/platform/ManifestBuilder.kt), dentro `capability()`:

```kotlin
put(
    capacita(
        nome = "follow_me",
        descrizione = "Il robot segue la persona che sta parlando.",
        categoria = "movement",
        parametri = JSONObject().put("type", "object").put("properties", JSONObject()),
    )
)
```

**Dichiara solo ciò che l'esecutore sa davvero fare.** Un manifest che promette più di quanto il robot mantiene si traduce in un modello che chiama azioni inesistenti.

### 3 · Collegarla

In [`DomusMindService.kt`](android/app/src/main/java/it/agentifisici/temi/service/DomusMindService.kt), dentro `esegui()`:

```kotlin
"follow_me" -> {
    mostra(Stato.MOVIMENTO, "Ti seguo")
    esecutore.seguimi(id)
}
```

### 4 · Dare al robot qualcosa da dire

In [`agent.py`](platform/app/agent.py), nella tabella `CONFERME`:

```python
"follow_me": "Ti seguo.",
```

Quando il modello chiama un tool non produce testo: senza questa riga il robot partirebbe muto.

### 5 · Guardare anche la rete di sicurezza

**Questo passo non era nell'elenco, e aggiungendo `follow_me` è saltato fuori.**

La piattaforma rifiuta le azioni di categoria `movement` se nella frase non riconosce un'intenzione di movimento. Il guard cercava verbi come *vai*, *portami*, *accompagnami*: su «vienimi dietro» e «resta con me» il modello sceglieva il tool giusto e la validazione lo scartava.

Le richieste di essere seguiti stanno ora in `FORME_DI_SEGUIMENTO` dentro [`agent.py`](platform/app/agent.py), come locuzioni intere — non come verbo isolato, perché «il cane mi segue sempre» non chiede niente a nessuno.

Regola generale: **una capacità nuova va guardata anche dal guard**, non solo dal manifest.

### 6 · Riavviare l'app

Il manifest viene rinviato a ogni avvio, la piattaforma ricostruisce i tool, e l'LLM può usare la capability nuova.

**Nota quello che non hai toccato:** nessun prompt, nessuna lista di azioni sulla piattaforma, nessun `if` nell'agente. La piattaforma impara cosa sa fare il robot **dal robot**. È il motivo per cui il manifest esiste, ed è ciò che permetterà di aggiungere una telecamera senza riaprire questo file.

### Poi provala

Prima a tavolino, senza robot:

```bash
cd platform && python3 -m unittest discover -s tests
```

Poi a voce: *"Ehi temi… seguimi."* E infine il caso che conta, quello che **non** deve muovere niente: *"il robot mi segue sempre"* — una frase che nomina il seguire senza chiederlo.

---

## Scrivere un piano

Un piano è testo, una riga per passo. Si scrive nell'editor
dell'amministrazione, e quello che si legge è quello che succede.

```
nome                     un passo senza argomento
nome: argomento          un passo con il suo unico argomento
# così si commenta       le righe vuote e i commenti si ignorano
```

**Un solo argomento per passo, e il nome del parametro si legge dal catalogo
vero.** Quando lo si indovinava, `send_email: guarda questa foto` finiva dentro
`location`: il piano si salvava senza un lamento e falliva quando partiva.

### Chi esegue cosa

I nomi disponibili vengono da quattro famiglie, e la differenza è **chi li fa**:

| famiglia | chi esegue | esempi |
|---|---|---|
| **dispositivo** | il robot o la telecamera, per nome nel suo manifest | `goto_location`, `say`, `ask`, `play_media`, `capture_image`, `attendi_persona`, `pausa`, `apri_cassetto` |
| **piattaforma** | chi sta in mezzo; non blocca il piano | `send_email`, `imposta_ambito`, gli strumenti MCP che scrivono |
| **riscritta** | nessuno: diventa un passo del dispositivo al momento di consegnarla | `torna_indietro` → `goto_location`, `chiedi_si_o_no` → `ask`, `informazioni_qui` → `ask` |
| **struttura** | non si esegue: governa la coda | `sempre:`, `se <verdetto>:`, `ricomincia` |

Un piano si può associare **solo a chi sa eseguirlo**, e non basta che il
dispositivo dichiari `goto_location`: deve avere *quella stanza* sulla mappa.

### Decidere, e ripetersi

```
sempre:                              il piano ricomincia quando finisce
  goto_location: ingresso
  attendi_persona: 90                lascia un verdetto
  chiedi_si_o_no: Vuoi entrare?      ne lascia un altro
  se si:
    say: Prego
  se no:
    say: Va bene
  se non_capito:
    say: Ci riproviamo
```

I verdetti sono cinque: **`si`**, **`no`**, **`non_capito`** da
`chiedi_si_o_no`; **`qualcuno`**, **`nessuno`** da `attendi_persona`. `sì` con
l'accento vale come `si`. Li dichiara la capacità stessa: una capacità nuova che
sa rispondere sì o no non richiede di toccare né il compilatore né l'esecutore.

Tre regole, e ognuna chiude un difetto vero:

- **`se` deve venire subito dopo la sua domanda.** Un passo qualunque in mezzo
  consuma il verdetto.
- **Preso un ramo, i fratelli non si guardano più.** Senza, una domanda
  annidata sovrascrive il verdetto di quella esterna, e il piano dice due
  congedi di fila alla stessa persona.
- **`sempre:` sta solo in cima, e da solo.**

`ricomincia` chiude il giro e riparte dall'inizio. Serve alla persona che se ne
va a metà: un robot rimasto solo deve poter rinunciare, invece di finire il giro
parlando a una stanza vuota. Fuori da un `sempre:` viene rifiutato — la parola
promette che ci sarà un'altra volta.

### Quanto dura un passo

**Un passo finisce quando la cosa è finita, non quando è cominciata.** Vale la
pena saperlo perché decide il ritmo di quello che si scrive:

| passo | dura |
|---|---|
| `say` | quanto la frase pronunciata |
| `play_media` | quanto il contenuto, o finché qualcuno dice «basta» |
| `ask`, `chiedi_si_o_no` | finché la persona risponde, o scade |
| `apri_cassetto` | quanto la persona che carica il cassetto |
| `attendi_persona: n` | finché arriva qualcuno, al massimo *n* secondi |
| `pausa: n` | *n* secondi |
| `send_email` | **non blocca**: parte e si va avanti |

Le frasi si accodano da sole, quindi due `say` di fila si sentono tutte e due —
ma il piano avanza solo dopo la prima. Una `pausa` fra le due dà a chi ascolta
il tempo di capire.

⚠️ **Nessun passo può durare più di dieci minuti**: è la scadenza oltre la quale
la piattaforma dimentica un piano fermo. `attendi_persona` e `pausa` sono
limitati a cinque minuti, `play_media` a otto, proprio per restare sotto.

### Fermare un piano

Un `sempre:` gira finché qualcuno non lo ferma. Tre modi, e vale la pena
conoscerli tutti e tre:

1. **«fermati»** a voce — vale anche mentre il robot sta facendo una domanda;
2. il pulsante **Ferma** in *Attività*, che compare quando qualcosa sta girando
   (la pagina si ricarica da sé ogni dieci secondi);
3. da sé, dopo **tre giri di fila** senza nemmeno un passo riuscito.

Fermare vuol dire anche **non ricominciare**: le esecuzioni chieste a mano e
non ancora partite vengono buttate via insieme al piano in corso.

---

## Dove sta cosa

```
platform/app/
  agent.py       il cervello: manifest → tool → LLM → validazione
  devices.py     accoppiamento e manifest
  security.py    API key
  store.py       SQLite
  main.py        /interact e /continue
  admin.py       le pagine di amministrazione
  capacita.py    cosa sa fare la piattaforma stessa
  compiti.py     i piani: lettura, validazione, chi può eseguirli
  esecuzione.py  i piani a metà: passi rimasti, immagini e risposte prodotte
  luogo.py       cosa appartiene a questa stanza e cosa a tutte
  regole.py      innesco → piano
  mcp.py         gli strumenti di qualcun altro
  pagine.py      l'HTML, tutto qui dentro

oakd/
  agente.py             il secondo dispositivo: si accoppia, dichiara, obbedisce
  prova_profondita.py   la sonda con cui si è deciso come riconoscere una caduta

ezviz/
  agente.py             le due telecamere del giardino: RTSP in casa, YOLO sul Mac
  configurazione.json   quali telecamere, a quale indirizzo

tools/
  prova_ezviz.py        cosa rispondono le telecamere, in casa e dal cloud
  mcp_comune.py         protocollo MCP, cache e configurazione, una volta sola
  mcp_locale.py         server MCP: farmacie aperte e meteo, da fonti dichiarate
  mcp_web.py            server MCP: ricerca sul web, con la fonte di ogni estratto
  mcp_prova.py          server MCP finto, solo per collaudare il protocollo
  bench_degrado_reale.py  quanti strumenti regge il modello, sul sistema vero
  presentazione/        il documento per chi sta fuori, rigenerabile

android/app/src/main/java/it/agentifisici/temi/
  service/       DomusMindService — il robot vive qui, non nell'interfaccia
  voice/         wake word, ASR, TTS
  actions/       fast-path locale ed esecutore
  platform/      client HTTP e costruzione del manifest
  ui/            la schermata, il volto e la scena dei contenuti
  locker/        i cassetti: seriale, tastierino, «Ho finito»
  camera/        scatto senza interfaccia
  config/        PIN, endpoint, accoppiamento, codice dei cassetti
```

Le due OAK-D hanno **un file di configurazione ciascuna** — `oakd/configurazione.json` e `oakd/configurazione-2.json` — e girano come due processi dello stesso agente. `python3 oakd/agente.py --elenca` dice quale scheda è collegata a quale porta e quale configurazione la rivendica.

---

---

Le lezioni imparate sul campo — cinquantatré, ognuna costata una prova sul
robot vero — stanno in [LEZIONI.md](LEZIONI.md).
