# DomusMind — Piattaforma agentica per agenti fisici

## Specifiche di sistema

> Stato: bozza v1 — 2026-08-08
> Contesto: assistenza a persona anziana in **abitazione privata**.
> Primo agente fisico: **robot temi V2**.
>
> **"DomusMind" è un nome di lavoro.** Il marchio è già usato da BAAI per una
> linea di modelli per robot e registrato da robominds per una piattaforma di
> controllo robot: va cambiato prima di qualunque uso fuori dall'ambito
> didattico. Per questo l'`applicationId` dell'app è `it.agentifisici.temi`,
> costruito sull'architettura e non sul nome — così la scelta resta reversibile
> senza reinstallare né riaccoppiare nulla.

---

## 1. Visione

Una piattaforma che fa da **cervello agentico** per dispositivi capaci di percepire e agire nell'ambiente — chiamati **agenti fisici**. I dispositivi non contengono intelligenza: dichiarano cosa sanno fare, eseguono, riferiscono l'esito. La piattaforma capisce, decide, pianifica e ricorda.

L'obiettivo non è la sorveglianza ma **l'assistenza e l'allerta**: il sistema aiuta una persona e avvisa un essere umano quando qualcosa sembra fuori posto. Non valuta lo stato di salute, non diagnostica, non sostituisce nessuno.

### Principi

1. **Il dispositivo è muto, la piattaforma pensa.** Tutta l'intelligenza sta in un posto solo. Aggiungere un robot non significa riscrivere logica.
2. **Locale prima di tutto.** LLM, conoscenza ed elaborazione immagini girano in casa. Nessun fotogramma esce dall'edificio. È una scelta di privacy prima che tecnica.
3. **La sicurezza non passa dalla rete.** Ciò che deve funzionare sempre — fermarsi — è implementato sul dispositivo e non dipende dalla piattaforma.
4. **Un umano nel ciclo.** Il sistema segnala, un umano decide.
5. **Il codice deve essere insegnabile.** Sarà materiale didattico per studenti ITS che vi apporteranno modifiche. Moduli piccoli, nomi espliciti, nessuna astrazione furba. *Aggiungere una capability deve essere un'operazione documentata di pochi passi.*

---

## 2. Glossario

| Termine | Significato |
|---|---|
| **Agente fisico** | Dispositivo che percepisce e/o agisce: robot temi, telecamera OAK-D, futuri umanoidi |
| **Piattaforma** | Server locale: runtime agentico, LLM, conoscenza, scheduler, regole |
| **Capability** | Singola azione che un dispositivo sa eseguire, dichiarata come tool con schema dei parametri |
| **Manifest** | Insieme delle capability + contesto di supporto che un dispositivo invia alla registrazione |
| **Contesto di supporto** | Dati che rendono utilizzabili le capability: elenco location, media, app disponibili |
| **Skill** | Sequenza di azioni definita dall'amministratore, eseguibile su richiesta o a tempo |
| **Sessione** | Scambio conversazionale con memoria, associato a un utente |

---

## 3. Architettura

```
┌─────────────────────────────────────────────────┐
│  PIATTAFORMA (server locale)                    │
│                                                 │
│   Runtime agentico ── LLM locale                │
│         │                                       │
│         ├── Registro dispositivi + manifest     │
│         ├── Conoscenza (organizzazione/persona/ │
│         │              dispositivo)             │
│         ├── Scheduler skill            [fase 2] │
│         └── Regole evento → azione     [fase 3] │
└────────────────────┬────────────────────────────┘
                     │  HTTPS (fase 1)
                     │  + battito ogni 20 s (stato su, compiti giù)
        ┌────────────┴────────────┐
   ┌────▼─────┐            ┌──────▼──────┐
   │ temi V2  │            │   OAK-D     │
   │ (Android)│            │  [fase 3]   │
   └──────────┘            └─────────────┘
```

### 3.1 Niente canale persistente, né in fase 1 né in fase 2

Questa sezione prevedeva un WebSocket in fase 2, perché la piattaforma potesse *spingere* i compiti programmati al dispositivo. **La decisione è stata rovesciata**: il dispositivo continua a chiedere, con lo stesso battito che già usa per sapere se la piattaforma è viva.

Le ragioni, in ordine di peso:

1. **La direzione della connessione è una proprietà di sicurezza.** Con il polling il dispositivo resta un client puro: nessuna porta in ascolto, nessuna regola sul router, nessuna traversata di NAT, e la piattaforma non deve mai poter raggiungere l'interno di una casa. Il giorno che un agente stesse su un'altra rete, sarebbe l'unica cosa che continua a funzionare.
2. **I socket semiaperti sono la classe di guasto peggiore per questo sistema:** una connessione che *sembra* viva e non lo è produce un robot che smette di obbedire senza che nessuno se ne accorga. Il Wi-Fi del temi V2 fa risparmio energetico — misurato, ci si perde la connessione ADB. Una GET periodica non ha stati intermedi.
3. **Su Android 6 una connessione lunga significa wakelock e doze.** Un GET ogni venti secondi su un robot alla presa non costa nulla e non ha niente da mantenere.
4. **Il recupero dopo un riavvio è gratuito e verificato:** a piattaforma riaccesa il robot si riallinea da solo e rimanda il manifest, senza che nessuno parli. Con un canale persistente la piattaforma dovrebbe tenere il registro di chi è connesso e riconciliare a ogni riaggancio.

Il prezzo è la **latenza**, fino a un intervallo di battito. Per un promemoria delle otto che parte alle 08:00:14 non cambia nulla, e per gli eventi la direzione è comunque dispositivo → piattaforma, cioè una POST. **In nessuno dei due sensi serve un push.**

#### Come diventa il battito in fase 2

Oggi è un `GET /health` anonimo che serve solo a sapere se la piattaforma c'è. Diventa una chiamata autenticata per dispositivo che, nella stessa richiesta:

- **porta su** lo stato di §4.2 — batteria, `busy`, posizione corrente;
- **porta giù** il compito eventualmente dovuto a quell'ora, già sotto forma di piano.

Le due metà della fase 2 che sembravano separate — canale di stato e scheduler — sono la stessa chiamata.

Tre regole che ne discendono:

- **L'orologio sta sulla piattaforma.** Il dispositivo non chiede che ore sono: chiede se c'è qualcosa per lui. Un calendario replicato sul robot vorrebbe dire due orologi che divergono e promemoria cancellati che continuano a partire.
- **La precedenza si decide in un posto solo.** Se il dispositivo dichiara `busy`, la piattaforma non consegna il compito e lo ripropone al battito successivo (§7.3).
- **Consegna al più una volta.** Un compito consegnato è marcato come preso e confermato a esecuzione conclusa su `/continue`, con riarmo a scadenza se il dispositivo muore nel mezzo.

---

## 4. Il manifest delle capability

È il cardine di tutto il sistema. Ogni dispositivo dichiara le sue capacità **già nella forma di tool definitions**, così che la lista di tool passata all'LLM sia generata a runtime dall'unione dei dispositivi registrati.

Aggiungere una OAK-D o un umanoide non richiede di toccare un prompt.

### Tre parti: azioni, stato, eventi

Un dispositivo non offre soltanto azioni. Confondere le tre cose è l'errore che si paga più caro, perché la **metà proattiva del sistema — ronda, allarmi, "il robot si accorge che" — vive sugli eventi**, non sulle azioni.

| Parte | Cos'è | Chi la usa |
|---|---|---|
| **Azioni** (`capabilities`) | Cosa il dispositivo sa fare | L'LLM le chiama come tool |
| **Stato** (`state`) | Cosa il dispositivo è adesso | Allegato a ogni richiesta; vincola lo scheduler |
| **Eventi** (`events`) | Cosa il dispositivo segnala spontaneamente | Innescano regole e skill senza che nessuno parli |

> **Fase 1 implementa solo le azioni.** Stato ed eventi sono definiti qui perché il manifest deve avere fin da subito la forma giusta — aggiungere due chiavi a un formato già in uso è indolore, cambiarne la struttura no. La loro implementazione è materia di fase 2.

```json
{
  "device_id": "temi-a3f21c",
  "kind": "robot.temi",
  "name": "Temi",
  "capabilities": [
    {
      "name": "goto_location",
      "description": "Porta il robot in una location nota della mappa.",
      "category": "movement",
      "parameters": {
        "type": "object",
        "properties": {
          "location": {
            "type": "string",
            "description": "Nome esatto della location",
            "enum_from_context": "locations"
          }
        },
        "required": ["location"]
      }
    }
  ],
  "context": {
    "locations": ["cucina", "salotto", "camera", "bagno", "home base"],
    "aliases": {
      "camera": ["camera da letto", "dove si dorme"],
      "home base": ["base", "stazione di ricarica"]
    },
    "media": [],
    "apps": []
  },

  "state": ["battery", "charging", "location", "busy"],
  "events": ["person_detected", "person_lost", "goto_status", "low_battery"]
}
```

`state` ed `events` dichiarano *quali* grandezze il dispositivo sa riportare. In fase 1 restano array vuoti: il campo esiste, il contenuto arriva dopo.

**`aliases` non è un dettaglio di comodo.** I nomi sulla mappa li ha scritti chi ha configurato il robot, non chi ci parla: sulla mappa reale di prova compaiono `window soggiorno` ed `entrance`, e non esiste una location `camera` pur esistendo `window camera` e `cameretta`. Nessuno dirà mai *"portami a window soggiorno"*, e *"portami in camera"* — la frase più naturale possibile — non troverebbe corrispondenza. La piattaforma espande gli alias insieme all'`enum` prima di passare i tool all'LLM.

Rinominare le location sul robot è la scorciatoia, e va fatta quando si può. Ma su un dispositivo altrui, o in una casa che non è la tua, non potrai rinominare niente: per questo l'alias resta nel manifest.

**`enum_from_context`** è la chiave della robustezza: la piattaforma espande il valore ammesso a partire dal contesto reale del dispositivo, così l'LLM non può inventare una location inesistente. La validazione avviene **due volte** — sulla piattaforma prima di inviare, e sul robot prima di eseguire.

**`category`** classifica il rischio ed è ciò che governa i permessi e la fast-path locale:

| Category | Significato | Trattamento |
|---|---|---|
| `movement` | Il robot si muove fisicamente | Interrompibile, con timeout, mai automatica senza stato noto |
| `speech` | Parla o ascolta | Libera |
| `media` | Riproduce o acquisisce contenuti | Libera in fase 1 |
| `communication` | Chiama, invia messaggi | Richiede conferma esplicita |
| `system` | Ricarica, riavvio | Riservata all'amministratore |

### 4.1 Catalogo azioni del temi

| Capability | Category | API SDK | Fase |
|---|---|---|---|
| `stop()` | movement | `stopMovement()` | **1 — solo locale**, ferma anche il seguimento |
| `goto_location(location)` | movement | `goToLocation()` | 1 |
| `goto_home()` | movement | `goToLocation("home base")` | 1 |
| `follow_me()` | movement | `beWithMe()` | 1 — **implementata** |
| `say(text)` | speech | `speak(TtsRequest)` | 1 |
| `ask(text)` ✅ | speech | `speak()` + `wakeup()`, **non** `askQuestion()` | 1 |
| `turn_by(degrees)` ✅ | movement | `turnBy(degrees)` | 2 |
| `tilt_head(degrees)` ✅ | movement | `tiltAngle(degrees)` | 2 |
| `set_volume(level)` ✅ | speech | `robot.volume` | 2 |
| `set_speed(speed)` ✅ | **system** | `goToSpeed` **e** `setFollowSpeed()` | 2 |
| `start_detection()` ✅ | perception | `setDetectionModeOn(true, 2.0f)` | 2 |
| `stop_detection()` ✅ | perception | `setDetectionModeOn(false)` | 2 |
| `video_call(contact)` | communication | `startTelepresence()` | 2 |
| `guide_to(location)` | movement | | 2 |
| `play_media(nome)` ✅ | media | `VideoView` / `ImageView` / `MediaPlayer`, non SDK | 2 |
| `stop_media()` ✅ | media | idem | 2 |
| `capture_image()` | media | **API Camera di Android**, non SDK | 2 |
| `apri_cassetto(numero)` ✅ | **locker** | seriale USB verso Arduino, non SDK | 2 |
| `chiudi_cassetto(numero)` ✅ | **locker** | idem | 2 |
| `attendi_persona(secondi)` ✅ | perception | `detectionModeOn` + attesa, non SDK | 2 |
| `pausa(secondi)` ✅ | system | nessuna API: sta fermo | 2 |
| `launch_app(id)` | system | | 3 |

Le ultime due **compaiono nel manifest solo se i cassetti ci sono**, e quante ce ne sono lo dice la configurazione dell'app: la stessa proprietà per cui due robot, uno con i cassetti e uno senza, ricevono cataloghi diversi senza che la piattaforma sappia niente di cassetti.

Le note che pesano più della tabella.

**`ask` è il meccanismo di conferma** che tutto il disegno di sicurezza presuppone. Senza, ogni azione è "spara e spera"; con, il robot può chiedere *"Vuoi che ti accompagni in bagno?"* prima di muoversi. Per questo sta in fase 1 e non in fase 2.

Implementata, ma **non con `askQuestion()`**: quello passa dall'NLU di temi e litigherebbe con la nostra pipeline vocale. Si pronuncia la domanda con `speak()`, si aspetta il `COMPLETED` **di quella frase** e si apre il microfono con `wakeup()`. Tre cose misurate sul robot che il disegno non poteva indovinare: il silenzio **non produce nessun evento ASR** (il timeout è nostro, o l'azione resta appesa per sempre); `WakeupOrigin` arriva sempre `UNKNOWN` su 16405, quindi il wakeup programmato va marcato da noi per non essere scambiato per l'utente; e una `speak()` sopra un'altra **non si accoda, le rovina entrambe**. Il dettaglio in PIANO.md.

**`set_speed` è `system` anche se parla di spostamenti.** La categoria decide se scatta la guardia sull'intenzione di movimento, e questa capacità non muove niente: cambia un'impostazione. Dichiarata `movement` faceva scartare proprio le frasi che la chiedono davvero — «rallenta», «non riesco a starti dietro» — che non contengono nessun verbo di spostamento. È anche l'unica capacità che **cambia il robot in modo duraturo**: resta piano finché qualcuno non lo rialza.

**`tilt_head` non è un vezzo.** La testa va da −30° (tutto in giù) a +50°, e la telecamera sta a circa un metro da terra: **senza inclinarla il robot non vede mai il pavimento.** L'idea della ronda che rileva una persona a terra dipende in silenzio da questa capability — e anche a −30° la porzione di pavimento inquadrata è di pochi metri. Va misurata sul robot vero prima di prometterla.

**`video_call` è la capability di maggior valore umano del sistema.** Per una persona che vive sola, "chiama mia figlia" vale più di tutto il resto messo insieme. È in fase 2 solo perché richiede contatti e account temi configurati, non perché conti meno.

**Un passo dura quanto la cosa che fa.** Vale per `say` (quanto la frase), `play_media` (quanto il contenuto), `ask` (finché la persona risponde), `apri_cassetto` (quanto la persona che carica), `attendi_persona` e `pausa`. Le prime due riferivano l'esito **all'avvio**, e il 28 agosto si è visto cosa comporta: il robot ha chiesto «vuoi informazioni?» sopra al video appena lanciato, e all'ultima tappa di una visita è partito verso l'uscita nel millisecondo del congedo. La cautela originale — «un video lungo terrebbe in sospeso il piano oltre la scadenza» — era vera quando fu scritta e non lo è più: la scadenza sono dieci minuti **senza progressi**, non dieci in tutto. Ogni passo lungo ha comunque un tetto sotto quella soglia, così un flusso piantato produce un fallimento visibile invece di una sessione che sparisce in silenzio.

**Le frasi si accodano nel robot, perché temi non le accoda.** Una `speak()` sopra un'altra le rovina entrambe — misurato a 202 ms di distanza — e la difesa era chiedere a chi chiama di controllare prima. Ha retto finché i chiamanti erano pochi: alla fine di una visita sono partite **tre frasi in 133 ms** da tre punti che non si conoscevano, e non se n'è sentita nessuna. La fila sta ora nel punto da cui passano tutte, e ogni frase ha una scadenza perché un `COMPLETED` che non arriva non blocchi la coda.

**`play_media` prende il posto del volto.** Video e immagine occupano la scena; l'audio lascia il volto dov'è, perché una faccia che sparisce mentre parte una canzone è uno schermo nero che non spiega niente. Un'immagine, che da sé non finisce mai, resta esposta un numero di secondi dichiarato. L'ascolto rimane attivo durante la riproduzione, e «basta» la ferma senza passare dalla piattaforma — l'unica scorciatoia locale oltre allo stop; il passo si conclude come **riuscito**, perché chi salta un filmato vuole andare avanti, non annullare quello che sta facendo.

**`attendi_persona` non fallisce se non arriva nessuno**: riferisce il verdetto `nessuno`, su cui un piano può ramificare. Accende da sé il rilevamento — chiedere di aspettare una persona a occhi chiusi non vuol dire niente — e guarda **una volta al secondo** invece che una volta sola: la presenza del temi tremola, e un controllo istantaneo direbbe «non c'è nessuno» a una persona ferma davanti a un metro.

Una riga di descrizione nata da una misura: appena aggiunta, «fai partire la prova video» chiamava `video_call`. Le due parole si somigliano abbastanza da confondere un modello da 20 miliardi, e la correzione è una frase nella descrizione di `video_call` che rimanda esplicitamente a `play_media`.

**`apri_cassetto` non è un comando: è una transazione umana, e l'LLM non può chiamarla.** Fra l'apertura e la chiusura c'è qualcuno che carica dei farmaci, quindi il passo dura quanto la persona: tastierino, poi «Ho finito» con un conto alla rovescia, poi la chiusura. Sta fra le capacità **disponibili ai piani e non alla voce**, come `send_email`: un modello locale che durante una chiacchierata decide di aprire il cassetto delle medicine è un rischio che non vale la pena correre.

Tre vincoli che non sono negoziabili. Il **codice non si pronuncia mai** — si digita, ed è una sicurezza, non un'interfaccia. Il codice **non lascia il robot**: né manifest, né battito, né conoscenza, o finirebbe nel prompt del modello; su disco c'è un SHA-256 con un sale. E lo stato si chiama **`comandato_aperto`**, mai `aperto`: il mobile in uso non ha sensore, quindi il sistema sa di aver mandato il comando e non sa com'è finita. Finché un cassetto è comandato aperto **il robot non si muove**, e la guardia sta in `RobotExecutor` — l'unico punto del programma che muove il robot — perché metterla altrove vorrebbe dire una seconda porta senza lucchetto.

### 4.2 Stato del temi *(fase 2)*

Allegato a ogni battito. Serve all'agente per rispondere in modo sensato e allo scheduler per non chiedere l'impossibile.

| Campo | Stato |
|---|---|
| `busy` | ✅ usato dalla regola di precedenza (§7.3) |
| `battery` · `charging` | ✅ arrivavano già, ma venivano **scartati**: il battito li manda come campi propri e la piattaforma leggeva solo `state`, che il robot non riempie mai. Ora vengono ripiegati insieme |
| `location` | ✅ **posizione ricordata, non misurata** — vedi sotto |
| `detection_active` · `person_in_front` | da fare, ora che la rilevazione funziona (§4.3) |

**Sulla `location` c'è una precisazione che va detta, non sottintesa.** La regola è a tre strade, in quest'ordine:

1. **in viaggio → non lo sa.** Un robot fra due stanze non è in nessuna stanza;
2. **con la mappa → la stanza più vicina** alla posizione vera, o `null` se nessuna è abbastanza vicina;
3. **senza la mappa** (permesso `MAP` mancante) **→ l'ultima stanza raggiunta**, che è tutto ciò che resta.

⚠️ **`getPosition()` restituisce sempre `0,0,0` su questo launcher.** Misurato: robot arrivato in soggiorno, lettura ancora zero. E poiché l'origine dista 25 cm dal punto «home base», la stanza dedotta era **sempre** «home base». Non va usato.

La posizione vera arriva da **`OnCurrentPositionChangedListener`**, che consegna coordinate corrette un paio di volte al secondo, parla solo quando qualcosa cambia, e si aggiorna **anche quando il robot viene spostato a mano** — cioè copre il caso che il solo ricordo dell'arrivo non poteva coprire. Appena agganciato consegna una volta `0,0,0`: quello zero esatto va scartato, altrimenti dopo ogni riavvio dell'app il robot si dichiara alla base ovunque si trovi.

Se qualcuno sposta il robot a mano dopo un arrivo, il ricordo resta e mente: è il caso che la misura avrebbe dovuto coprire, e non può finché `getPosition()` non è affidabile.

Il valore nullo viaggia **esplicito, mai omesso**: «non lo so» distingue un robot in corridoio da uno che non ha ancora detto niente, e arriva fino al prompt del modello — che dichiara di non saperlo invece di ricostruirlo dalla conversazione, cioè di inventarlo.

La misura vera è possibile — `getPosition()` dà le coordinate e `getMapData()` quelle delle location, quindi «la più vicina entro un metro» è calcolabile — ed è il passo successivo naturale.

### 4.3 Eventi del temi *(fase 2)*

| Evento | Origine SDK | A cosa serve |
|---|---|---|
| `person_detected` / `person_lost` | `OnDetectionStateChangedListener` (`DETECTED` / `LOST` / `IDLE`) | Il robot si accorge che qualcuno è entrato nella stanza |
| `person_position` | `OnDetectionDataChangedListener` → `DetectionData` con **distanza e angolo** | Non solo "c'è qualcuno", ma dove |
| `user_interacting` | `OnUserInteractionChangedListener` | Alimenta la regola di precedenza di §7.3 |
| `goto_status` | `OnGoToLocationStatusChangedListener` | Già indispensabile per l'esecuzione passo-passo di §6 |
| `battery_low`, `lifted` | listener di sistema | Vincoli per lo scheduler |

> **La people detection funziona su 16405.** Misurata: `DETECTED`, poi distanza che scende da 1,29 m a 0,54 m mentre una persona si avvicina, poi `LOST` → `IDLE`. Ventuno eventi, con distanza e angolo.
>
> ⚠️ **Questo riquadro diceva il contrario, e lo diceva come «verificato sul campo».** La misura di allora era giusta — non arrivava nessun evento — la **diagnosi** era sbagliata: non era il launcher, erano tre no-op impilati nel nostro codice e nella nostra configurazione.
>
> 1. **`setDetectionModeOn(true, 0f)` non fa niente.** Serve una distanza maggiore di zero: con `2.0f` la modalità si accende. La versione senza distanza — quella usata allora — è equivalente a passare zero.
> 2. **Il permesso `SETTINGS` era negato.** Senza, la chiamata è un no-op silenzioso.
> 3. **E non si poteva chiedere**, perché nel nostro manifest mancava `com.robotemi.sdk.metadata.PERMISSIONS`. `requestPermissions()` tornava senza errore e scriveva soltanto in logcat *«There is no valid permission in metadata»*.
>
> Tutte e tre le chiamate rispondevano «riuscito». Da fuori, tre no-op impilati sono indistinguibili da una funzione che il launcher non ha — ed è così che un'osservazione corretta è diventata una conclusione falsa, scritta qui dentro per mesi.
>
> **La lezione di metodo:** «non succede niente» non è una diagnosi. Distinguere *«non si è accesa»* da *«è accesa e non vede nessuno»* richiede di **rileggere lo stato** (`detectionModeOn`) invece di dedurlo dall'assenza di eventi. Il giorno in cui quella lettura è stata fatta, la risposta è arrivata in cinque minuti.

### 4.3-bis Catalogo della OAK-D

Il secondo tipo di dispositivo, e la prova che il manifest regge: **nessuna riga della piattaforma è stata scritta per accoglierlo**.

| Capability | Category | Note |
|---|---|---|
| `start_detection()` ✅ | sensing | Parte **sempre spenta**: una telecamera che comincia a guardare all'accensione è ciò che nessuno vuole in casa |
| `stop_detection()` ✅ | sensing | |
| `capture_image()` ✅ | media | **Stesso nome che sul robot**, di proposito: un piano scritto una volta si programma sull'uno o sull'altra |
| `tara_pavimento()` ✅ | sensing | Misura per mezzo minuto una persona **in piedi** e impara dove sta il pavimento in questa stanza |

| Evento | Significato |
|---|---|
| `person_detected` ✅ | Qualcuno è entrato nel campo visivo. **Stesso nome del robot**: una regola scritta per la telecamera vale sul robot senza cambiare una riga |
| `person_lost` ✅ | Non c'è più |
| `person_on_floor` ✅ | Qualcuno è a terra da almeno venti secondi. Porta il **numero di persone presenti** |
| `person_recovered` ✅ | Chi era a terra si è rialzato |
| `tarata` ✅ | Il pavimento di questa stanza è stato misurato: porta pendenza, campioni e intervallo di distanze |
| `taratura_fallita` ✅ | Troppo pochi campioni, o tutti alla stessa distanza |
| `rilevamento_incerto` ✅ | La condizione di caduta c'è ma le osservazioni sono troppo poche per crederci. **La telecamera sta vedendo a singhiozzo** |

Nello stato, oltre a `detection_active` e `pavimento_tarato`, viaggiano `fotogrammi` e `flusso_fermo_da_s`: «rilevamento acceso» dice che l'interruttore è su, non che dall'altra parte del cavo arrivi qualcosa.

**Ce n'è più di una, e ciascuna ha il suo file.** Due OAK-D identiche sulla stessa macchina se le scambiano all'avvio, quindi ogni configurazione dichiara l'`mx_id` della scheda che le appartiene. Il campo `luogo` finisce nel manifest come `locations`, che è ciò che lega la conoscenza di una stanza agli eventi della telecamera che la guarda.

Cinque note che pesano più della tabella.

**`person_on_floor` è una postura, non un evento.** Quello che si riconosce è una persona distesa in basso, non il momento della caduta — e per questo l'evento non si chiama «caduta». Resta una segnalazione a un essere umano: §9 continua a valere per intero, e il modo giusto di usarla è una regola che manda il robot a guardare e a **chiedere** se va tutto bene prima di allertare qualcuno.

**Il conteggio delle persone serve alla regola, non alla telecamera.** Se in stanza c'è anche qualcuno in piedi, con ogni probabilità sta già soccorrendo. Il dispositivo riferisce il fatto; decidere cosa significa spetta alla piattaforma, che è l'unica ad avere il contesto.

**`tara_pavimento` è una capacità e non un file di configurazione**, e la differenza è pratica: con una telecamera per stanza, l'alternativa sarebbe modificare un file su ogni macchina. Così l'installazione è un pulsante. La telecamera dichiara nello stato `pavimento_tarato`: una che sorveglia una stanza con la soglia di un'altra **deve dirlo**, o il giorno in cui una caduta non viene vista nessuno saprà perché.

**La taratura va per telecamera, e adesso è dimostrato.** Con una sola OAK-D restava il dubbio che la pendenza si potesse dedurre da una legge generale. Due schede identiche nella stessa stanza danno `0,145·Z` e `0,082·Z` per la persona in piedi: dipende da quanto sono alte e inclinate, e la differenza è quasi del doppio. La seconda telecamera è poi verificata **nei due versi** — una persona distesa la vede (quota 0,93 su 130 campioni), una in piedi non la chiama caduta (otto minuti di presenza continua, zero eventi) — e resta scoperto solo il caso di mezzo, la persona seduta, che una soglia non separa. La taratura pretende inoltre **almeno due metri di escursione fra il campione più vicino e il più lontano** — 241 campioni tutti entro un metro producono una pendenza sbagliata *per difetto*, cioè un pavimento troppo alto, cioè persone in piedi scambiate per persone a terra.

**«Non ho visto abbastanza» non è «ho visto una caduta».** La finestra scorrevole si riempie solo dei fotogrammi in cui qualcuno è stato visto e si svuota per età: se la telecamera vede a singhiozzo — un collegamento USB che cade, per dire — restano tre osservazioni sparse su venti secondi e la quota sale a 1,0 su tre campioni. Serve un minimo di **campioni** oltre al minimo di tempo, e quando la condizione c'è ma le prove no lo si dice con `rilevamento_incerto` invece di tacere. Per la stessa ragione l'evento `person_on_floor` riporta i numeri **della finestra** — campioni, quota, quanti sotto il piano — e non quelli dell'istante in cui è scattato: un evento deve raccontare la prova che lo ha prodotto.

### 4.4 Fuori dal catalogo dell'agente

Alcune API dell'SDK restano disponibili all'amministratore dalla piattaforma, ma **non vengono mai esposte all'LLM come tool**:

- `skidJoy(x, y, smart)` — guida grezza. Un modello che sbaglia un segno manda il robot addosso a qualcuno
- `saveLocation()` / `deleteLocation()` — mutare la mappa
- impostazioni di sistema

È la differenza fra "il sistema può farlo" e "l'agente può deciderlo".

**Caso a parte: `patrol(locations, nonstop, times, waiting)`**, che l'SDK offre già pronto (minimo 3 location, attesa 3–60 s, ripetizioni configurabili). È letteralmente la ronda descritta in §9, disponibile gratis. **Non viene usata comunque**: non dà riscontro tappa per tappa e non permette di inserire "acquisisci un'immagine e valutala" a ogni fermata, che è l'intero scopo della ronda. La sequenza resta guidata dalla piattaforma, come da §6.

### 4.5 Da verificare prima di prometterle

1. ~~**Acquisizione di immagini fisse.**~~ **Verificato l'11/08/2026: si può.** L'SDK effettivamente non espone nulla — c'è `getMapImage()`, che è la mappa, e la gestione dei media, ma nessuna API di scatto. La strada è la **normale API Camera di Android**: entrambe le telecamere si aprono e scattano a **4208×3120** (~1 MB in JPEG) in poco meno di 4 secondi. Camera 0 è dichiarata posteriore (orientamento 90°), camera 1 frontale (270°).

   Tre conseguenze per il progetto:
   - **la ronda di §9 è realizzabile sul temi stesso**, senza hardware aggiuntivo;
   - 13 megapixel sono molti di più del necessario per capire se una persona è a terra: **le immagini vanno ridimensionate prima di uscire dal robot**, per la banda e perché a un modello di visione non servono;
   - lo scatto impiega circa 4 secondi: va bene per una ronda, **non** per un'interazione conversazionale.

   Verificato in seguito, scattando davvero: il JPEG esce **capovolto**, e `CameraInfo.orientation` non dice la verità (dichiara 90°, la rotazione che raddrizza è 180°). La correzione va misurata guardando la foto, per ciascuna telecamera.

   Resta da verificare cosa succede **durante una telepresenza**, quando il launcher tiene occupata la telecamera.
2. **Prerequisiti della telepresenza** — contatti e account temi in un contesto domestico.
3. **Riconoscimento facciale** sul launcher 16405: potrebbe non essere disponibile, ed è comunque la funzione con più implicazioni sulla privacy.
4. **Copertura reale del pavimento** con la testa a −30°.

---

## 5. Registrazione e sicurezza

L'utente propone: il robot genera un ID univoco, entra nella piattaforma, ottiene una API key. Il flusso è corretto, con **una aggiunta necessaria**: senza un passaggio di autorizzazione chiunque sulla rete potrebbe registrare un dispositivo.

**Flusso di accoppiamento (pairing):**

1. L'amministratore genera sulla piattaforma un **codice di pairing** a scadenza breve.
2. Il robot calcola il proprio `device_id` (derivato dal numero di serie, stabile fra reinstallazioni).
3. Il robot invia `device_id` + codice di pairing all'endpoint configurato.
4. La piattaforma verifica il codice, registra il dispositivo, restituisce una **API key**.
5. Il robot la conserva e la usa in ogni chiamata successiva (`Authorization: Bearer`).
6. Il robot invia il manifest.

La API key è revocabile dalla piattaforma. Il `device_id` resta stabile: revocare e ri-accoppiare non crea un dispositivo nuovo.

### 5.1 La piattaforma tiene l'indirizzo del dispositivo

A ogni contatto la piattaforma registra `last_seen_ip` e `last_seen_at`. L'indirizzo di origine è già nella richiesta HTTP e non va chiesto a nessuno; il dispositivo lo invia comunque anche nel corpo, insieme a nome host e SSID, perché con un proxy o un NAT di mezzo l'indirizzo di origine sarebbe quello sbagliato.

Così **la piattaforma è la rubrica dei dispositivi**: sa sempre dove sono, senza scansioni di rete e senza che nessuno digiti indirizzi. In sviluppo serve anche a ritrovare il robot per l'ADB quando il DHCP gli cambia indirizzo sotto i piedi.

### 5.2 L'endpoint deve restare modificabile

La schermata di configurazione del dispositivo deve permettere di **cambiare l'indirizzo della piattaforma in qualsiasi momento**, non solo al primo avvio e non solo a dispositivo non accoppiato.

Il motivo è asimmetrico rispetto a §5.1: la piattaforma impara da sola dov'è il robot, ma il robot **non** può imparare da solo dov'è la piattaforma. Se il server cambia indirizzo, l'unico posto dove rimediare è lo schermo del robot — e se quella schermata fosse raggiungibile solo prima dell'accoppiamento, si resterebbe chiusi fuori.

*(In fase 2: annuncio mDNS del servizio da parte della piattaforma e scoperta automatica dal dispositivo, così l'indirizzo non va più digitato. In fase 1 basta una prenotazione DHCP.)*

### 5.3 Protezione della configurazione sul dispositivo

Quando l'app diventa la schermata iniziale del robot, la sua configurazione è raggiungibile da **chiunque tocchi lo schermo** — un visitatore, o la persona assistita che sta cercando di capire come si spegne. Cambiare l'indirizzo della piattaforma o riaccoppiare il dispositivo produce un robot che smette di funzionare senza che nessuno sappia perché.

La configurazione è quindi protetta da un **PIN**, con due scelte deliberate:

- **Si imposta all'accoppiamento, non è predefinito.** Una password distribuita insieme all'app è pubblica per definizione: la conosce chiunque legga il codice o possieda un altro dispositivo. Prima dell'accoppiamento non c'è nulla da proteggere e la configurazione resta aperta, come è necessario per poterla fare.
- **Non esiste una via di recupero secondaria.** PIN perso significa azzerare i dati dell'app e riaccoppiare con un codice nuovo. Costa mezzo minuto e non lascia in giro una porta di servizio — che in un sistema che vive in casa di qualcuno è ciò che conta davvero.

### 5.4 Amministrazione della piattaforma

Gli endpoint di gestione — elenco dispositivi, codici di accoppiamento — richiedono un **account amministratore**, con sessione a cookie. Restano separati dagli endpoint dei dispositivi, che si autenticano con la propria API key: sono due popoli diversi con due credenziali diverse.

**La password non è predefinita.** Al primo avvio la piattaforma ne genera una casuale e la stampa una volta sola, per la stessa ragione del PIN sul robot (§5.3): una password distribuita insieme al software è pubblica per definizione. Si cambia dalla pagina di amministrazione.

La pagina mostra tre cose, e sono quelle che servono a chi non ha un terminale aperto: il **codice di accoppiamento** leggibile, l'**elenco dei dispositivi** con l'ultimo contatto, e le **ultime interazioni** — cosa è stato detto al robot e cosa ha risposto. Quest'ultima non è diagnostica: è la domanda *"cosa ha fatto oggi"* posta da chi si fida del sistema per assistere una persona, e in fase 2 — quando il robot agirà di propria iniziativa — sarà l'unico modo per rispondere.

**Limiti dichiarati:** niente HTTPS e niente protezione CSRF. Su una LAN domestica con un amministratore sono accettabili; **non lo sono più nel momento in cui la piattaforma esce di casa**, e vanno affrontati prima.

---

## 6. Protocollo di interazione

Un turno conversazionale, con esecuzione **passo per passo** guidata dalla piattaforma. Il robot non riceve mai un piano da eseguire alla cieca: riceve un'azione, la esegue, riferisce l'esito, e la piattaforma decide la successiva.

Questo è il motivo per cui la navigazione può fallire — porta chiusa, percorso bloccato, batteria — e solo la piattaforma ha il contesto per decidere se riprovare, saltare o avvisare.

### 6.1 Turno

```
POST /api/v1/interact
{
  "device_id": "temi-a3f21c",
  "session_id": null,
  "utterance": "portami in cucina",
  "device_state": {
    "battery": 87, "charging": false,
    "location": "salotto", "busy": false
  }
}
```

```json
{
  "session_id": "s-7c1e",
  "say": "Va bene, andiamo in cucina.",
  "action": {
    "action_id": "a-001",
    "name": "goto_location",
    "arguments": { "location": "cucina" }
  },
  "end_turn": false
}
```

Il robot pronuncia `say`, esegue `action`, poi riferisce:

```
POST /api/v1/continue
{
  "session_id": "s-7c1e",
  "action_id": "a-001",
  "status": "success",       // success | failed | aborted | timeout
  "detail": "arrivato a cucina"
}
```

La piattaforma risponde con un altro `say` / `action`, oppure con `end_turn: true` che chiude il turno.

**Regole:**
- **`say` è testo da pronunciare, non da leggere.** Deve arrivare al robot già privo di formattazione: niente asterischi, elenchi puntati, titoli o righe a capo. Il modello scrive per uno schermo anche quando gli si chiede di non farlo — alla prima prova reale il robot ha letto ad alta voce gli asterischi della *Divina Commedia* e nove trattini di un elenco di stanze. La ripulitura sta sulla piattaforma, unico punto da cui passano tutte le frasi.
- **`say` non deve contenere dettagli interni.** Gli alias delle location servono al modello per capire, non a chi ascolta: il robot dice il nome principale della stanza, non i suoi sinonimi.
- `say` e `action` sono entrambi opzionali; almeno uno deve essere presente se `end_turn` è `false`.
- Un turno ha un numero massimo di passi (default 8) per impedire cicli.
- Se la piattaforma non risponde entro il timeout, il robot pronuncia un messaggio di degrado e chiude il turno.

---

## 7. Comportamento del robot in modalità RUN

### 7.1 Fast-path locale

Alcune richieste **non** vengono inviate alla piattaforma. Il criterio non è la latenza ma il rischio:

> Se il fallimento del riconoscimento è pericoloso o irritante, gestiscilo localmente.
> Se produce solo una risposta sbagliata, mandalo alla piattaforma.

| Frase | Gestione |
|---|---|
| "stop", "fermati", "ferma" | **Sempre locale.** Mai in rete, mai in coda, priorità assoluta |
| "vai in *&lt;location esistente&gt;*" | Locale se il nome combacia esattamente con una location nota |
| "torna alla base" | Locale |
| "seguimi", "vieni con me" | Locale: forme esplicite, nessun parametro |
| "riposati" | Locale → standby, da cui si torna con la wake word |
| "spegniti", "puoi spegnerti" | Locale → **conferma parlata**, poi spegnimento vero |
| tutto il resto | Piattaforma |

Lo STOP locale è un **requisito di sicurezza**: se la rete cade mentre il robot si muove verso una persona, "fermati" deve funzionare.

#### Riposo e spegnimento

Stanno nel fast-path **non per velocità ma per esclusione**: nessun modello linguistico deve poter spegnere il robot di casa. Il criterio è quello di `apri_cassetto` e `send_email` — capacità che esistono per chi scrive un piano o per chi parla al robot, mai per chi genera il testo in mezzo. Non compaiono nel manifest, quindi non esiste un tool che le raggiunga.

Lo spegnimento è **l'unica azione del sistema da cui non si torna via software**: niente battito, niente piattaforma, niente `adb`. Qualcuno deve andare fisicamente dal robot e premere il pulsante, e in una casa dove vive una persona sola «qualcuno» può voler dire domani. Per questo:

- il robot **chiede conferma** e senza un sì esplicito resta acceso;
- il sì deve essere **tutta la risposta** — nuclei di assenso più poche parole di contorno. «Sì grazie» e «va bene dai» passano; «si può rimandare?» no, perché `si` in italiano è anche un pronome. L'asimmetria è voluta: un sì riconosciuto per sbaglio spegne il robot, un sì non riconosciuto costa di ripetere la parola;
- silenzio, frase incomprensibile e «fermati» detto nel frattempo finiscono tutti allo stesso posto: resta acceso;
- lo spegnimento **si dichiara alla piattaforma prima di avvenire**, altrimenti il battito si interrompe e basta — indistinguibile da un guasto di rete;
- l'esito si **verifica**: `Robot.shutdown()` non restituisce niente, quindi l'unica misura è «fra 45 secondi siamo ancora qui?». Se sì, il robot lo scrive nel registro e lo mostra a schermo.

Un interruttore in configurazione disattiva lo spegnimento a voce. Non è lì la protezione — quella è la conferma — ma serve a una casa in cui chi ci vive non può raggiungere fisicamente il robot per riaccenderlo.

Il riposo non ha né conferma né interruttore: da lì si torna dicendo «Ehi temi».

### 7.1.1 La wake word interrompe già la navigazione

Comportamento nativo del temi, misurato sul campo: **pronunciare la wake word ferma il robot in movimento**, 158 ms dopo. Non è una nostra scelta e non si può ignorare.

Due conseguenze:

- **C'è un freno prima del nostro.** Quando l'utente dice *"Ehi temi… fermati"*, il robot è già fermo alla prima parola: il nostro STOP arriva su una macchina che non si muove più. Va a vantaggio della sicurezza, ma non sostituisce lo STOP — serve comunque per annullare la destinazione e per i casi in cui il movimento riparte.
- **Un `abort` subito dopo una wake word non è un fallimento.** L'app deve distinguerlo, altrimenti annuncia a voce un errore che non è avvenuto — ed è successo davvero nelle prove. In questo dominio un robot che racconta il falso costa più di un robot silenzioso.

### 7.1.2 Il launcher si prende il primo piano da solo

Secondo comportamento nativo misurato: **durante un'interazione vocale il launcher di temi porta in primo piano le proprie schermate**, mandando l'app in secondo piano senza che nessuno l'abbia chiesto.

Il processo dell'app resta vivo, ma se i suoi listener sono agganciati alla *visibilità* dell'activity (`onStart`/`onStop`) vengono staccati — e l'app smette di ricevere gli aggiornamenti di navigazione proprio mentre il robot si muove.

È successo davvero: il robot è arrivato a destinazione, l'app non l'ha saputo, e due minuti dopo il timeout ha annunciato a voce un fallimento mai avvenuto. **Un robot che racconta il falso è peggio di un robot muto**, e in un contesto di assistenza è la classe di difetti che conta di più.

Due conseguenze di progetto:

- **I listener vanno legati alla vita dell'app, non alla sua visibilità** (`onCreate`/`onDestroy`, e in prospettiva un foreground service).
- È un'altra faccia dello stesso problema della kiosk mode: finché l'app non è la schermata iniziale selezionata, il launcher si considera padrone dello schermo.

### 7.2 Degrado senza rete

Se la piattaforma non risponde: il robot resta operativo con il solo fast-path e lo dichiara ("Non riesco a collegarmi, posso solo spostarmi tra le stanze").

### 7.3 Stato e conflitti *(rilevante dalla fase 2)*

Modello di stato del dispositivo: `idle` / `in_conversation` / `executing` / `charging` / `low_battery`.

**Regola di precedenza: l'interazione con la persona presente ha sempre priorità su un compito programmato**, che viene rimandato e non annullato.

---

## 8. Conoscenza *(fase 3)*

Tre livelli separati fin dalla prima riga di codice, perché servono a governare i permessi:

- **Organizzazione** — procedure, informazioni generali della casa
- **Persona** — terapia, abitudini, contatti familiari
- **Dispositivo** — location, media, app disponibili

Tenerli distinti impedisce che informazioni riservate a una persona vengano pronunciate in un altro contesto.

---

## 9. Limiti dichiarati

Da comunicare in modo esplicito a chiunque userà o valuterà il sistema.

**Il patrol fotografico non è un rilevatore di cadute.** Una ronda ogni 30 minuti significa, nel caso peggiore, una persona a terra per 29 minuti. È una *ronda di cortesia* che raccoglie segnali e allerta un umano. Chiamarla rilevamento cadute sarebbe scorretto e pericoloso.

**I piani salvati non hanno parametri.** Un piano è una sequenza fissa: «vai in cucina e di' che è ora delle medicine», non «vai in {stanza} e di' {frase}». Richiamarlo a voce lo esegue com'è scritto. I piani parametrici sono il passo successivo naturale, e finché non ci sono, una procedura che cambia stanza va salvata due volte.

**Il robot non può decidere se rispondere a una videochiamata.** L'SDK non espone alcun `answer` né `reject`: la risposta automatica è un'impostazione di temi, fuori dal controllo di questo sistema. Ne consegue che chi è nei contatti del robot, unito alla configurazione di temi, determina chi può aprire una telecamera dentro casa — e che l'unica garanzia che la piattaforma può offrire è **la registrazione**: ogni chiamata, con la sua direzione, finisce fra gli eventi del dispositivo.

**La presenza richiede un permesso che qualcuno deve concedere a mano.** Funziona (§4.3), ma dipende dal permesso `SETTINGS` di temi, che si concede toccando una finestra sullo schermo del robot. Non è aggirabile da codice, ed è giusto così: una telecamera che comincia a guardare va accesa da una persona. Ne consegue però che **dopo un ripristino del robot va riconcesso**, e che senza di esso tutto tace senza dirlo.

**La wake word non sente sempre.** È il rilevatore di temi, a monte del nostro codice, e non è regolabile: i tentativi mancati non arrivano nemmeno all'app. Gli altri due inneschi — tocco sullo schermo e presenza — servono anche a questo.

**Non è un dispositivo medico.** Il sistema segnala anomalie apparenti a un operatore umano; non valuta condizioni cliniche.

**Le fotografie restano in casa, tranne quando un avviso le porta fuori.** È la sola eccezione, ed è deliberata: la capacità `send_email` della piattaforma allega l'ultima fotografia scattata durante il piano, perché un avviso senza figura non serve a chi lo riceve mentre è fuori. Quella fotografia passa dal provider di posta e non è più sotto il controllo di questa casa. Non si attiva da sola: esiste solo se qualcuno scrive un piano che la usa, configura un destinatario e fornisce la password.

**Le fotografie restano in casa.** Arrivano alla piattaforma, sul disco del Mac, e si vedono solo dopo l'accesso da amministratore; si conservano le ultime 200 per dispositivo e si possono eliminare una a una. Nessuna copia esce dalla rete locale.

**Le regole sono indipendenti, e non si innescano a vicenda.** Una regola è *innesco → piano*, senza condizioni dentro: chi vuole comportamenti articolati ne scrive più d'una. Ciò che nasce da una regola **non è un innesco** — la fotografia scattata da un piano lanciato da una regola non ne fa scattare un'altra. Senza questo divieto basterebbe «arriva un'immagine → scatta una foto» per riempire una casa di fotografie a ciclo continuo. La pausa minima per regola è la seconda rete sotto la prima.

**Alcune capacità sono della piattaforma, non dei dispositivi.** Mandare un avviso non è di un robot né di una telecamera: è di chi sta in mezzo. La piattaforma dichiara quindi un proprio manifest, con la stessa forma di quello di un dispositivo, e un piano può mescolare le une e le altre — *vai lì, fotografa, avvisa*. Chi esegue si decide dal nome del passo. **Queste capacità non sono a disposizione del modello conversazionale**: un modello locale che durante una chiacchierata decide di scrivere a qualcuno è un rischio che non vale la pena correre. Sono disponibili ai piani, che li scrive una persona.

**Trattamento dati.** Immagini di persone in contesto assistenziale sono dati particolari (art. 9 GDPR): servono base giuridica e informativa, e verosimilmente una valutazione d'impatto. L'elaborazione interamente locale è la scelta progettuale che rende il sistema difendibile.

---

## 10. Fasi

| Fase | Contenuto | Stato |
|---|---|---|
| **1** | Spina dorsale: pairing, manifest **delle sole azioni**, voce, LLM con tool, azioni di movimento, STOP locale | **in corso** |
| **2** | Canale persistente, **stato ed eventi (§4.2–4.3)**, scheduler, skill programmate, precedenze, media e immagini — *sequenze, media e immagini già in funzione* |  |
| **3** | RAG vero e proprio (la conoscenza come note nel prompt è già in funzione), regole evento → azione, seconda tipologia di dispositivo (OAK-D), interfaccia di amministrazione |  |

### Fuori dalla fase 1, esplicitamente

RAG · scheduler · visione · secondo dispositivo · multi-utente · notifiche esterne · **stato ed eventi del dispositivo**: dichiarati nel manifest come campi vuoti, non implementati.

**Rientrata in fase 1 in corso d'opera:** l'amministrazione minima (§5.4). Era stata tagliata sul presupposto che bastasse un file di configurazione. Accoppiando il primo robot si è visto che non basta: il codice andava letto dal log del server e digitato a mano sul robot. Funziona finché c'è uno sviluppatore con un terminale aperto, e non funziona per nessun altro. L'interfaccia resta comunque **minima** — caricare documenti, definire skill e programmare orari governerebbero funzioni che ancora non esistono.
