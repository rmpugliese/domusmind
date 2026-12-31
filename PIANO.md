# DomusMind — Piano di implementazione, fase 1

> Obiettivo: **interazione vocale di base con il temi, end-to-end e reale, in due settimane.**
> Sviluppatore singolo. Riferimento: [SPECIFICHE.md](SPECIFICHE.md)

---

## Cosa significa "fatto" alla fine della fase 1

Una persona dice **"Ehi, temi"**, poi *"portami in cucina"*, e il robot ci va.
Dice *"che tempo fa"* e il robot risponde con la voce dell'agente.
Dice *"fermati"* e il robot si ferma **anche se la rete è staccata**.

Tutto questo con la piattaforma che gira sul Mac, un LLM locale, e un robot registrato con la sua API key che ha dichiarato le proprie capacità.

Niente interfaccia web, niente RAG, niente scheduler, niente telecamere.

**Ma non si aspetta la fine per vedere qualcosa:** dopo M1 parli col robot, dopo M2 lo mandi dove vuoi. Sono i primi tre giorni.

---

## Perché quest'ordine, e perché è cambiato

La prima stesura metteva il movimento in fondo e la registrazione del dispositivo all'inizio, per prudenza: non sapevamo se l'ASR restituisse il testo a un'app terza, se un SDK moderno girasse sul launcher 16405, se un modello locale sapesse chiamare i tool.

**Le abbiamo misurate tutte e tre, e sono tutte a posto.** La prudenza ha fatto il suo lavoro; tenerla adesso costerebbe solo tempo.

Quindi:

- **L'anello vocale viene prima del pairing.** Per parlare col robot serve un indirizzo, non una registrazione: il pairing e il manifest servono all'LLM per sapere *chi* è il robot e cosa sa fare, cosa che in un'eco non serve. Spostarli dopo anticipa di due giorni la prima interazione vera.
- **Il movimento a voce viene prima dell'LLM.** Il fast-path locale — *"fermati"*, *"vai in cucina"* — è logica sul robot che confronta la frase con le location reali. Non passa dalla piattaforma né da un modello. Un giorno di lavoro, e **non è un prototipo da buttare**: è esattamente lo STOP e la navigazione di base previsti in §7.1 delle specifiche.

---

## Scelte tecnologiche

| Componente | Scelta | Motivo |
|---|---|---|
| Piattaforma | **Python + FastAPI** | Unico ecosistema dove LLM, RAG e visione sono tutti di casa. E gli studenti ITS lo conoscono meglio di Kotlin. |
| LLM | **gpt-oss-20b in locale**, via API OpenAI-compatibile | Misurato: 11/11 sul banco di prova, ~1,2 s a richiesta su M4 Pro. Nessuna ragione per passare dal cloud. |
| Trasporto | **HTTP, richiesta/risposta** | L'iniziativa è sempre del dispositivo, anche in fase 2: i compiti programmati vengono **chiesti** al battito, non spinti. Il WebSocket previsto in origine è stato abbandonato (SPECIFICHE §3.1). |
| App robot | **Kotlin**, `minSdk 23`, `targetSdk 30` | 23 è obbligato da Android 6. 30 rende gestibile l'HTTP in chiaro verso il Mac. |
| SDK temi | **`com.robotemi:sdk:1.136.0`** | Verificato funzionante sul launcher 16405. |
| Persistenza | **SQLite** | Un dispositivo, una casa. Postgres quando servirà davvero. |

### Il modello locale: misurato, non supposto

Avevo inizialmente consigliato di partire con un modello ospitato, temendo che i modelli locali sbagliassero troppo spesso le chiamate ai tool. **Il banco di prova** (`tools/bench_local_models.py`) **ha smentito il timore.**

Undici utterance italiane realistiche — comandi letterali, colloquiali, riferimenti indiretti, location inesistenti, domande di conoscenza — con le vere tool definition del temi:

| Modello | Corretti | Latenza a regime |
|---|---|---|
| **gpt-oss-20b** (MLX MXFP4, 12 GB) | **11/11** | ~1,2 s |
| llama3.2 3B | 9/11 | ~0,25 s |

Si parte quindi **direttamente in locale**, con LM Studio come server OpenAI-compatibile sulla porta 1234.

**Nota operativa importante:** il primo caricamento del modello richiede ~41 secondi. Il modello va tenuto **residente in memoria** (disattivare lo scaricamento automatico in LM Studio), altrimenti la prima interazione dopo un periodo di inattività è inutilizzabile. Con 48 GB di RAM tenere occupati 12 GB non è un problema.

**I due errori di llama3.2 sono più istruttivi del punteggio** e vanno tenuti presenti anche usando modelli migliori:

1. *"Portami in giardino"* → ha inventato `location='giardino'` nonostante l'`enum`. È la ragione d'essere della doppia validazione: il robot rifiuta e lo comunica.
2. *"Come ti chiami?"* → ha chiamato `follow_me()`. Una domanda di cortesia che mette in moto il robot: **è il fallimento pericoloso di questo sistema**, un falso positivo su un tool di categoria `movement`.

Da cui una regola di progetto: *nessuna azione `movement` viene eseguita se l'utterance non contiene un'intenzione di movimento riconoscibile.* Un controllo a valle del modello, non una speranza riposta nel modello.

### Nota sul traffico in chiaro

Il Mac è sulla LAN, quindi HTTP semplice. Con `targetSdk 30` Android blocca il cleartext per impostazione predefinita: serve un `network_security_config.xml` che lo consenta. Cinque righe, ma senza si perde un pomeriggio. Già presente dal progetto iniziale.

---

## Struttura

```
temirobot/
├── SPECIFICHE.md
├── PIANO.md
├── backup/apk/               # copie degli APK rimossi dal robot
├── tools/                    # banco di prova modelli
├── platform/                 # Python — la piattaforma
│   ├── app/
│   │   ├── main.py           # FastAPI
│   │   ├── devices.py        # pairing, API key, manifest
│   │   ├── interact.py       # /interact e /continue
│   │   ├── agent.py          # LLM + tool dal manifest
│   │   └── models.py
│   └── requirements.txt
└── android/                  # Kotlin — l'app del robot
    └── app/src/main/java/it/agentifisici/temi/
        ├── MainActivity.kt
        ├── config/           # endpoint, pairing, API key
        ├── voice/            # wake word, ASR, TTS
        ├── platform/         # client HTTP
        └── actions/          # esecutore + fast-path locale
```

---

## Milestone

Ognuna ha un **criterio di accettazione verificabile**. Le verifiche sul robot si fanno via ADB — installazione, log, screenshot — senza doverne stare davanti.

### M0 · Ambiente — ✅ fatto

JDK 21 Temurin **aarch64 nativo** in `~/Library/Java/JavaVirtualMachines/jdk-21.0.12+8` (l'Homebrew della macchina è quello Intel: installandolo da lì Gradle sarebbe girato sotto Rosetta). Progetto Android con AGP 8.7.3 / Gradle 8.9 / Kotlin 2.0.21. Piattaforma FastAPI in ascolto su `0.0.0.0:8000`.

> **Verificato:** l'app si installa sul temi, `onRobotReady(true)` scatta, il robot annuncia in italiano quante posizioni conosce. `/health` e `/api/v1/interact` rispondono.

**Guadagno inatteso:** ho anticipato la lettura di `getLocations()`, che ha restituito le 9 location reali della mappa di casa. Il rischio principale della registrazione è già chiuso.

---

### M1 · Anello vocale — ✅ fatto → **parli col robot**

> **Verificato su entrambi i lati.** "Portami in giardino" → ASR → `POST /api/v1/interact` → risposta → TTS. Sul Mac: `192.168.1.13 - "POST /api/v1/interact" 200 OK`.
>
> **Il giro di rete costa 37 ms.** Con l'LLM locale a ~1,2 s, un turno completo starà attorno a 1,4 s: dentro il tollerabile davanti a un robot.


Wake word → ASR → `POST /api/v1/interact` → risposta → TTS. La piattaforma fa da eco.

Endpoint scritto nella schermata di configurazione, **modificabile in qualsiasi momento e non solo al primo avvio**: se il Mac cambia indirizzo, l'unico posto dove rimediare è lo schermo del robot. Serve inoltre un foreground service perché l'ascolto sopravviva.

> **Fatto quando:** dico "Ehi, temi, buongiorno" e il robot risponde "Hai detto: buongiorno", con il testo passato dalla piattaforma sul Mac.

---

### M2 · Movimento a voce, senza LLM — ✅ fatto → **lo mandi dove vuoi**

> **Prova decisiva:** "vai in salotto" → il robot è andato in **soggiorno**. "Salotto" non esiste sulla mappa: solo la tabella di alias dell'app sa tradurlo. Nessun dubbio su chi ha comandato il movimento.
>
> **Stop: 9 ms** fra il risultato ASR e `stopMovement()`.
>
> Emerso dal campo: la navigazione fallisce davvero (*"Ostacolo di altezza"*, *"Ostacolo al suolo"* → abort su una corsa verso il bagno) — la ragione per cui le sequenze le guida la piattaforma passo per passo, e non il robot alla cieca.
>
> Corretto dopo la prova: il confronto sulle location è su **parola intera**. La prima versione cercava sottostringhe e ha funzionato per caso ("base" dentro "homebase").


Il fast-path locale di §7.1: la frase riconosciuta viene confrontata con le location reali lette da `getLocations()`; se combacia, `goToLocation`. Più lo **STOP, che non passa mai dalla rete**.

> **Fatto quando:**
> 1. "vai in cucina" → il robot ci va, senza che la piattaforma sia coinvolta
> 2. "fermati" → si ferma **con il Wi-Fi del Mac spento**
> 3. una stanza inesistente → il robot lo dice, invece di provarci

**Prima milestone in cui il robot si muove.** Area sgombra e una persona presente.

Capisce solo i **nomi esatti** della mappa: *"portami dove si dorme"* arriva con l'LLM. Per questo conviene rinominare le location con i nomi che una persona pronuncerebbe davvero — vedi i rischi in fondo.

---

### M3 · Pairing e manifest — ✅ fatto

> **Verificato:** accoppiamento con codice → API key; `/interact` risponde **401** senza chiave e con chiave falsa, 200 con quella giusta; manifest ricevuto con **3 capability e 9 location**, alias inclusi; `last_seen_ip` registrato. Dopo un riavvio della piattaforma il dispositivo resta accoppiato e la chiave continua a valere.
>
> **Il codice di accoppiamento dura 30 giorni** (`DOMUSMIND_PAIRING_DAYS`) e **non viene rigenerato a ogni avvio**: se ce n'è già uno valido si riusa. La prima versione lo rifaceva ogni volta, con una finestra di 15 minuti — e ha fatto fallire il primo accoppiamento reale. Il codice serve una volta sola nella vita del dispositivo: stringerlo non protegge granché e garantisce solo che sia scaduto quando serve. Da rivedere fuori dall'ambito domestico.
>
> ⚠️ **Corretto dopo: ora dura 24 ore** (`DOMUSMIND_PAIRING_HOURS`), e c'è un limite ai tentativi. Il ragionamento qui sopra confondeva due rimedi applicati insieme — smettere di rigenerare *e* allungare a trenta giorni — attribuendo al secondo il merito del primo. Vedi *Il codice che durava un mese*.


`/devices/pair` e `/devices/{id}/manifest`. L'app calcola il proprio `device_id`, si accoppia con un codice a scadenza, conserva la API key, invia capability e contesto. La piattaforma registra `last_seen_ip` e `last_seen_at` a ogni contatto: sa sempre dove sta il robot.

> **Fatto quando:** la piattaforma mostra il temi registrato con le sue capability e le location reali, e ogni chiamata successiva è autenticata con la API key.

---

### M4 · L'agente decide — ✅ fatto

> **gpt-oss-20b in locale, 10 casi su 10 corretti**, fra 1,1 e 1,7 secondi. Inclusi i tre difficili: l'alias *salotto → soggiorno*, il riferimento indiretto *"portami dove si dorme" → camera*, e il rifiuto di muoversi su *"in cucina non c'è più il latte"*.
>
> **Trovato e corretto qui:** quando il modello chiama un tool **non produce testo**. Il robot sarebbe partito muto — davanti a una persona anziana, la differenza fra un assistente e un elettrodomestico che si sposta da solo. Le frasi di conferma sono ora modelli fissi lato piattaforma: nessuna seconda chiamata all'LLM, nessun secondo in più.
>
> **Il caricamento del modello va in un thread separato**, con un timeout suo (180 s contro i 20 di un turno). Caricare e rispondere sono due attese diverse e misurarle con lo stesso metro faceva fallire l'avvio.
>
> **13 test sulla validazione** (`python3 -m unittest discover -s tests`). Esistono perché il guard di movimento **non è mai scattato sul campo**: gpt-oss-20b non ha mai proposto un movimento su una frase innocua. Una rete di sicurezza che non scatta mai è una rete di cui non si sa niente, quindi la si fa scattare apposta.


La piattaforma costruisce la lista di tool dal manifest e la passa all'LLM. In questa milestone l'agente **decide ma non esegue**: le azioni vengono registrate, non inviate al robot.

> **Fatto quando:** a "portami in cucina" la piattaforma registra `goto_location(location="cucina")` con la location validata contro quelle reali, e il robot dice "Va bene, andiamo in cucina" — **senza muoversi**.

Separare la decisione dall'esecuzione permette di sbagliare senza conseguenze fisiche. Vale il giorno che costa, e ora vale di più di prima: da M2 l'esecutore esiste già, quindi un errore del modello avrebbe dove andare a finire.

---

### M5 · L'agente muove il robot — ✅ fatto

> **La prova di sicurezza, con la piattaforma spenta:** *"portami dove ci si lava"* → fallimento della rete riconosciuto in **88 ms** e detto onestamente; *"vai in bagno"* → parte lo stesso; *"stop"* → si ferma. Ciò che è pericoloso sbagliare non passa dalla rete, dimostrato ora che la rete è davvero nel giro.
>
> **Sotto controllo dell'agente:** *"portami dove ci si lava"* → `goto_location(bagno)`, interrotto dalla wake word, riportato come `aborted — interrotto dalla wake word`, **senza annunciare un fallimento che non c'era**.
>
> **Quattro difetti trovati e corretti in questa milestone, tutti scoperti solo muovendo il robot vero:**
>
> 1. **I listener erano legati alla visibilità dell'activity.** Il launcher si prende il primo piano da solo (§7.1.2): l'app perdeva l'ascolto del navigatore, non vedeva l'arrivo, e due minuti dopo il timeout annunciava un fallimento mai avvenuto. Spostati su `onCreate`/`onDestroy`.
> 2. **Riaprendo l'app nasceva una seconda istanza** che si agganciava a sua volta: ogni frase eseguita due volte, due `goTo` che si annullavano, un altro fallimento annunciato e falso. Risolto con `launchMode="singleTask"`; la soluzione strutturale è il foreground service di M7.
> 3. **Il robot ha pronunciato la parola «null».** `optString` di `org.json` non restituisce stringa vuota per un null JSON: restituisce `"null"`.
> 4. **La memoria della conversazione inquinava le decisioni.** Dopo *"portami dove si dorme" → camera*, alla richiesta *"vai dove si mangia"* il modello ha risposto ancora camera — e il robot ci è andato. Due cause: nello storico veniva registrata una risposta vuota quando il modello chiamava un tool, e la chiave di sessione era fissa per dispositivo, quindi non scadeva mai.
>
> Tre dei quattro producevano lo stesso sintomo: **il robot diceva qualcosa di falso**. In un sistema di assistenza è la classe di difetti che conta più di tutte, e nessuno di essi sarebbe emerso senza far muovere la macchina in una casa vera.


Si collega la decisione dell'agente all'esecutore già scritto in M2: whitelist, doppia validazione, timeout, esito riportato con `/continue`. Più il **controllo di intenzione di movimento** a valle del modello. La conferma parlata nei casi ambigui era prevista qui e **non è stata fatta in M5**: è arrivata molto dopo, come capacità `ask`, quando è servita davvero per l'accompagnamento.

> **Fatto quando:**
> 1. "portami in cucina" → il robot ci va e la piattaforma riceve `success`
> 2. una location inventata dall'LLM viene rifiutata dal robot, che lo dice
> 3. "come ti chiami?" non fa muovere niente

---

### M6 · Kiosk mode e volto dell'app — ✅ fatto

> **Kiosk attivo e verificato dal robot stesso:** `isSelectedKioskApp()` restituisce vero, e l'app lo dichiara all'avvio invece di lasciarlo dedurre. **Cinque domande di conoscenza su cinque sono arrivate all'agente**, zero *"non penso di seguirti"*. Durante una navigazione il launcher non si è più preso lo schermo.
>
> **PIN sulla configurazione**, raggiungibile con un tocco prolungato sull'intestazione. Un tocco breve mostra e nasconde il registro.
>
> **Quattro difetti d'interfaccia trovati usandola sul robot vero, non guardandola in uno screenshot:**
>
> 1. La tastiera numerica copriva il pulsante di conferma del PIN, rendendolo irraggiungibile. Risolto col tasto ✓ della tastiera e con il riordino del layout.
> 2. **Testo bianco su campo chiaro**: PIN e indirizzo della piattaforma erano di fatto invisibili mentre li si digitava.
> 3. Il PIN era mascherato. Su un touchscreen a distanza di braccio il rischio vero non è chi guarda alle spalle, è **sbagliare cifra senza accorgersene**: ora si vede mentre lo si digita.
> 4. **Il robot leggeva ad alta voce il markdown** — gli asterischi della *Divina Commedia*, i trattini di un elenco di nove stanze, e persino gli alias interni delle location. Il prompt ora lo vieta e la piattaforma ripulisce comunque il testo: chiedere al modello è un'indicazione, la ripulitura è una garanzia.


Tre cose che stanno insieme perché scattano tutte nello stesso momento: quando l'app diventa la schermata iniziale del robot.

**Kiosk mode e `OVERRIDE_NLU`**, per zittire il NLU nativo che oggi risponde prima dell'app e a volte le ingoia del tutto l'utterance.

**L'interfaccia vera.** Fino a qui il registro che scorre è stato la cosa più utile da avere sullo schermo, e impaginare prima sarebbe stato lavoro fatto due volte. Da adesso quello schermo è il volto del sistema: stato del robot, cosa ha capito, cosa sta facendo. Il registro resta, dietro.

**Il PIN sulla configurazione.** Finché l'app è una fra tante, una schermata di impostazioni aperta è innocua. Da schermata iniziale non lo è più: chiunque passi davanti al robot — un visitatore, o la persona assistita che cerca di capire come si spegne — può cambiare l'indirizzo della piattaforma o riaccoppiare il dispositivo. Il risultato è un robot che smette di funzionare senza che nessuno sappia perché.

> **Fatto quando:**
> 1. a una domanda qualsiasi risponde **solo** l'agente, e temi non dice più "potresti essere più specifico"
> 2. la configurazione chiede il PIN
> 3. lo schermo mostra qualcosa che si può guardare senza vergogna

**Sul PIN, due scelte deliberate.** Si imposta **all'accoppiamento**, non è predefinito: una password distribuita con l'app è pubblica per definizione — la conosce chiunque legga il codice o abbia un altro robot. E **non esiste una via di recupero secondaria**: PIN perso significa azzerare i dati dell'app (`adb shell pm clear`) e riaccoppiare. Costa trenta secondi e non lascia in giro una porta di servizio, che in un sistema che vive in casa di qualcuno è ciò che conta.

**Attenzione:** impostare l'app come schermata iniziale sostituisce la schermata personalizzata attuale. Reversibile con un tap, ma da decidere insieme prima di farlo.

Questa milestone **sblocca anche la people detection** (§4.3): senza kiosk mode non arrivano gli eventi di presenza. Non è quindi solo una rifinitura della voce — è il presupposto di tutta la parte proattiva di fase 2.

---

### M7 · Rifinitura — ✅ fatto

> **Prova del riavvio superata due volte:** 60 e 80 secondi dallo spegnimento al manifest rinviato alla piattaforma, senza che nessuno tocchi niente. Entrambi i meccanismi hanno funzionato, e in quest'ordine: il launcher apre l'app come schermata iniziale, e il `BootReceiver` arriva dopo su un servizio già vivo.
>
> **L'SDK è uscito dall'activity.** `DomusMindService` in primo piano possiede voce, esecutore e piattaforma; l'interfaccia è una finestra che può aprirsi e chiudersi senza che il robot smetta di ascoltare. È la sistemazione strutturale dei due difetti rattoppati in M5.
>
> **Sei difetti trovati usando il robot, non guardandolo:**
>
> 1. Il registro si duplicava a ogni ricollegamento dell'interfaccia.
> 2. La barra di temi si sovrapponeva all'intestazione (`hideTopBar()`).
> 3. **La schermata restava su "Ti ascolto…" per sempre** se dopo la wake word non arrivava nessuna frase — cosa normalissima. Ora torna a riposo da sola dopo dodici secondi.
> 4. **La rotella di temi girava all'infinito**: con `OVERRIDE_NLU` la conversazione è nostra e va chiusa con `finishConversation()`. Non lo facevamo in nessun ramo.
> 5. **Dalla configurazione non si usciva.** In kiosk mode non c'è il tasto indietro di sistema e non avevo previsto una via d'uscita: con la tastiera aperta si restava chiusi dentro. Difetto che rendeva inservibile tutto il resto.
> 6. **Il robot diceva «non riesco a collegarmi» quando la piattaforma era solo lenta.** LM Studio scarica il modello dopo l'inattività e ricaricarlo supera gli 8 secondi di timeout. Ora la piattaforma tiene il modello caldo da sé, e il robot distingue il lento dall'irraggiungibile.
>
> **[README.md](README.md)** con la procedura in cinque passi per aggiungere una capability, l'esempio reale `follow_me`, e l'elenco delle cose imparate a spese nostre.


Degrado senza rete con messaggio onesto. Riconnessione. Configurazione persistente. README che spieghi **come si aggiunge una capability**, perché sarà il primo esercizio degli studenti.

> **Fatto quando:** il robot si riavvia, riparte in RUN senza intervento, e funziona.

---

### M8 · Amministrazione — ✅ fatto

> **Verificato:** `/` senza sessione rimanda al login, `/api/v1/devices` senza sessione risponde **401**, la password sbagliata torna al login, quella giusta apre la sessione — e la API key del robot continua a funzionare per conto suo, perché sono due autenticazioni separate.
>
> **Cinque pagine con navigazione**, non una sola: Panoramica, Dispositivi, Attività, Accoppiamento, Impostazioni. La prima versione era una pagina unica, e alla prova dei fatti è risultata scomoda con più di un dispositivo e cieca sulla cosa più interessante che la piattaforma sa — cosa ciascun dispositivo sa fare.
>
> La **scheda del dispositivo** mostra capacità con categoria e parametri, posizioni sulla mappa **con i loro alias**, stato ed eventi dichiarati, manifest completo, e la revoca della chiave. Accoppiare un robot non richiede più di leggere un log da un terminale.
>
> **Password generata al primo avvio e stampata una volta sola**, mai predefinita — stessa ragione del PIN sul robot. Cambiabile dalla pagina.
>
> Nessuna dipendenza aggiunta: HTML scritto a mano, sessioni in un dizionario, PBKDF2 dalla libreria standard. Su una LAN domestica bastano, e restano leggibili da chi studia il progetto.
>
> **Limiti dichiarati in §5.4:** niente HTTPS, niente CSRF. Accettabili in casa, da affrontare prima di uscirne.


Account amministratore, autenticazione sugli endpoint di gestione, pagina web minima: elenco dispositivi con ultimo contatto, codice di accoppiamento leggibile, ultime interazioni.

Oggi `/devices`, `/pairing-code` e `/pairing-codes` sono aperti a chiunque sulla LAN, e per accoppiare il primo robot è stato necessario leggere il codice dal log del server e digitarlo a mano. Funziona finché c'è uno sviluppatore con un terminale aperto: **non funziona per nessun altro, e nemmeno per te fra due settimane.**

Resta minima di proposito. Caricare documenti, definire skill, programmare orari sono funzioni di fase 2 e 3, e quelle funzioni ancora non esistono: un'interfaccia per governarle sarebbe un guscio vuoto.

> **Fatto quando:** si accoppia un dispositivo nuovo dal browser, senza guardare i log e senza ADB.

---

## Calendario

| | Milestone | Giorni |
|---|---|---|
| ~~Fatto~~ | ~~M0 · M1 · M2 · M3~~ | ~~5,5~~ |
| Rimanente | M4 · M5 · M6 · M7 · M8 | 9 |

Circa **14,5 giorni-uomo** in totale, contro gli 11 della prima stesura. I tre giorni in più sono M6 cresciuta (volto dell'app e PIN) e M8 nuova.

È una scelta consapevole: le due settimane iniziali consegnavano il motore, e un motore che **solo chi l'ha scritto sa avviare**. Con questi tre giorni si consegna qualcosa che un'altra persona può usare — e in una dimostrazione la differenza si vede tutta.

Se il tempo stringe, il taglio resta **M6**, con il costo ormai più alto di prima: si rinuncia al controllo del flusso vocale, al volto dell'app, al PIN *e* alla people detection di fase 2.

---

## Dove le due settimane possono saltare

| Rischio | Probabilità | Contromisura |
|---|---|---|
| ~~`getLocations()` si comporta diversamente dall'atteso~~ | **risolto in M0** | 9 location lette correttamente |
| **I nomi delle location non sono quelli che una persona direbbe** | **certa** — sulla mappa c'è `window soggiorno`, `entrance`, e nessuna `camera` mentre esistono `window camera` e `cameretta` | Rinominare sulla mappa (in corso) + campo `aliases` nel manifest per l'LLM |
| Il foreground service su Android 6 non regge l'ascolto continuo | media | M1; ripiego: ascolto legato all'activity in primo piano |
| L'LLM sbaglia le chiamate ai tool | bassa — misurata 11/11 con gpt-oss-20b | `enum_from_context` + validazione doppia; il robot rifiuta e lo dice |
| Falso positivo su un tool `movement` da una frase innocua | media | Controllo di intenzione di movimento a valle del modello, prima dell'esecuzione |
| Modello scaricato dalla memoria → 41 s di attesa | alta se non configurato | Tenere il modello residente in LM Studio |
| Spazio su disco (21 GB liberi su 926) | alta se si scaricano modelli | gpt-oss-20b è già presente: per la fase 1 non serve scaricare nulla |
| Kiosk mode con effetti collaterali sulla schermata iniziale | media | M6 isolata e tardiva, così è rinunciabile |
| Indirizzi IP che cambiano | alta — il robot è già passato da .10 a .13 | Prenotazione DHCP per Mac e robot; endpoint modificabile dal robot |

---

## Dopo M8 — quanto è stato aggiunto lavorando sul robot vero

Nessuna di queste è una milestone: sono capacità e correzioni nate provando, tutte già installate e verificate.

| Aggiunta | Esito |
|---|---|
| `follow_me`, fermabile con `stop` | funziona; la guardia di movimento ha dovuto imparare «vienimi dietro» e «resta con me» |
| Inneschi di ascolto configurabili | **due su tre** allora: wake word e tocco. La presenza fu scritta, provata e rimossa perché «il launcher non risponde». ⚠️ **Diagnosi sbagliata**, corretta molto dopo: erano tre no-op impilati nel nostro codice, non un limite di 16405. Vedi *La presenza c'era* |
| Amministrazione a più pagine | sei pagine con menu: panoramica, dispositivi, scheda del singolo dispositivo con manifest e location, attività, immagini, accoppiamento, impostazioni |
| `capture_image` (telecamera 0) | scatto → invio → archiviazione associata al dispositivo, ~4 s. Due difetti trovati alla prima foto vera: capovolta, e quattro volte più pesante del previsto |
| Immagini in amministrazione | galleria raggruppata per dispositivo, eliminazione una a una, servite solo dopo l'accesso |
| Base di conoscenza | note scritte a mano, per la casa o per un dispositivo, messe **tutte** nel prompt a ogni domanda. Nessun indice, nessun recupero: finché stanno in poche pagine è la soluzione giusta, e non c'è recupero che possa sbagliare a scegliere. Verificato: risponde dalle note e **ammette di non sapere** quando le note non coprono la domanda |
| **Sequenze** | «vai in cucina e di' che la cena è pronta» → due passi, validati entrambi **prima** che il robot si muova, eseguiti uno alla volta. Misurato sul robot: 15,4 s di cammino, e la frase 119 ms dopo l'arrivo. Al fallimento del primo passo il resto viene abbandonato — verificato |
| **Richiamo a voce di un piano** | «fai il promemoria delle medicine» esegue il piano salvato con quel nome. Il modello sceglie fra i nomi esistenti, mai inventati, e deve aver sentito almeno una parola significativa del nome: senza quel controllo «come stai?» potrebbe far partire una ronda |
| **Compiti programmati** | piani salvati + orario + giorni. Il robot li **chiede** al battito, la piattaforma decide se consegnarli. Provato: compito eseguito 11 s dopo l'ora fissata, senza che nessuno parlasse |
| Battito ogni 20 s | il robot chiede alla piattaforma se è viva, invece di scoprirlo solo quando qualcuno parla. Rimanda il manifest da sé se la piattaforma è ripartita da zero. Verificato spegnendola e riaccendendola |
| `say(text)` | il robot pronuncia una frase su richiesta dell'agente: è il pezzo che mancava perché una **sequenza** di fase 2 possa dire qualcosa all'arrivo, non solo muoversi |

Il vincolo emerso è uno solo, ma pesa: **il launcher 16405 costa la people detection**, e con essa `person_detected`, `person_lost`, `person_position` e la metà proattiva della fase 2 (§4.3). Non è aggirabile dal lato applicativo.

> ⚠️ **Falso, e scoperto molto dopo.** Il vincolo non esisteva: erano tre no-op impilati nel nostro codice e nella nostra configurazione. Lascio la riga com'era perché è il punto in cui una conclusione sbagliata è entrata nel piano e ci è rimasta, condizionando anche la scelta di mettere la OAK-D per prima. Vedi *La presenza c'era*.

---

# Piano di lavoro — fase 2 e 3

Le milestone M0–M8 sono chiuse e la spina dorsale gira sul robot vero. Quello che segue è il seguito, deciso ragionando su tre direzioni: un secondo dispositivo, le regole innesco → azione, la telepresenza.

## M9 — La OAK-D come secondo dispositivo

**Perché per prima.** È l'unica delle tre direzioni che può rivelare un errore di architettura, e scoprirlo tardi costa molto più che scoprirlo adesso. Soprattutto: **restituisce quello che il launcher 16405 ci ha tolto**. Il temi non sa accorgersi di una presenza — verificato, il sensore non risponde all'SDK — mentre la OAK-D lo fa a bordo.

> ⚠️ Il temi **sa** accorgersi di una presenza: la diagnosi era sbagliata (vedi *La presenza c'era*). La motivazione qui sopra resta valida lo stesso — anzi, il momento in cui l'ho scritta è proprio quello in cui una conclusione non verificata ha cominciato a guidare le priorità. La OAK-D per prima è stata comunque la scelta giusta, ma **per il primo motivo, non per il secondo**. Tutta la metà proattiva del sistema, dichiarata bloccata in attesa di un aggiornamento del launcher e della licenza che ne consegue, rientra da un'altra porta.

Un guadagno che il robot non può dare: la OAK-D esegue il modello sul proprio processore e può riferire *«persona rilevata, postura a terra, confidenza 0,8»* **senza trasmettere un solo fotogramma**. Il robot, per far analizzare una foto, la foto la deve mandare.

**Processo separato, di proposito.** Se depthai va in crisi non deve portarsi dietro la piattaforma; e tenerlo fuori costringe la piattaforma a restare generica invece di ritagliarsi un'eccezione per la telecamera.

| | Cosa | Come si verifica sul campo |
|---|---|---|
| **M9.1** ✅ | Processo Python sul Mac che si accoppia con un codice, manda un manifest e compare fra i dispositivi | **Fatto.** `oakd-e999444b` accanto a `temi-d2f15f2b`, scheda leggibile con manifest, indirizzo e chiave. **Nessuna riga della piattaforma è stata toccata per accoglierlo** |
| **M9.2** ✅ | Battito ed esecuzione di `capture_image` su ordine della piattaforma | **Fatto.** Compito consegnato alle 09:54:01, scatto 1920×1080 di 99 KB alle 09:54:05, immagine #7 in galleria sotto **OAK-D**. Quattro secondi dall'ordine all'archiviazione |
| **M9.3** ✅ | Modello a bordo e invio degli eventi (`person_detected`, `person_lost`) | **Fatto.** YOLOv6-nano sul processore della telecamera, 8 fps, 80 classi. Verificato uscendo e rientrando nel campo visivo: `person_detected` 0.80 → `person_lost` dopo 10,4 s → `person_detected` 0.94. **Nessun fotogramma trasmesso**: gli eventi portano solo conteggio e confidenza. Il rilevamento è **spento di default** e si accende con `start_detection` |

**Due prove implicite dell'architettura**, ed è bene che arrivino presto:

- il campo `events` del manifest è dichiarato e vuoto dal primo giorno. La OAK-D lo riempie: se il progetto era giusto, **non deve cambiare niente nello schema**.
- la OAK-D non ha voce, non ha schermo, nessuno può svegliarla: il battito è l'unico modo in cui può ricevere ordini. È la conferma retroattiva che il polling era la scelta giusta (§3.1).

**Serve di nuovo:** un endpoint per gli eventi in ingresso e una pagina dove vederli. **Rischi:** depthai su Apple Silicon, permessi USB, conversione del modello in blob.

*Stima: mezza giornata per M9.1 e M9.2 insieme — il contratto esiste già — più una giornata per M9.3, quasi tutta dentro depthai.*

---

## M10 — Regole: innesco → azione ✅

Il **terzo oggetto** del sistema. C'erano il **piano** (cosa fare) e il **compito** (quando); mancava la **regola**: *su cosa*.

**Il progetto è cambiato in corsa, due volte, e in meglio.**

L'analisi delle immagini con un modello di visione, prevista qui, **è uscita da M10**: Roberto preferisce fidarsi del rilevamento della OAK-D, che dice già se c'è una persona, e valutare più avanti un modello solo che sia buono sia per la scelta dei tool sia per la visione. Le ragioni tecniche sono discusse in fondo, sotto *Fuori dalle milestone*.

Poi è arrivata l'idea che ha semplificato tutto: **alcune capacità sono della piattaforma, non dei dispositivi.** Mandare un'email non è di un robot né di una telecamera, è di chi sta in mezzo. Con questo, lo scenario che serviva una catena di due regole è diventato **un piano solo** — e il problema di come impedire le catene è sparito invece di essere risolto.

| | Cosa | Come è andata |
|---|---|---|
| **M10.1** ✅ | Capacità **della piattaforma** (`send_email`) e piani che mescolano passi del dispositivo e passi propri | «capture_image → send_email» sulla OAK-D: scatto alle 07:51:14, email con la foto in allegato alle 07:51:17. Un piano, due esecutori, e il legame fra i passi che regge — `send_email` allega *quella* foto, non una a caso |
| **M10.2** ✅ | Regola: **innesco → piano**, con fascia oraria, pausa minima, acceso/spento | `person_detected` dalla OAK-D alle 07:11:54 → regola scattata → robot all'ingresso alle 07:12:21. **Ventisette secondi** dal rilevamento all'arrivo, e nessuno ha chiesto niente a nessuno |
| **M10.3** ✅ | Lo scenario notturno intero | **Configurato senza scrivere una riga di codice**: due compiti (23:00 accendi il rilevamento, 06:00 spegni), una regola `person_detected` fra le 23 e le 6, un piano `goto_location → capture_image → send_email`. La fascia che scavalca la mezzanotte è coperta da test, perché è l'unica cosa che non si può collaudare aspettando. **Scattato davvero**, la notte del 20 agosto 2026, con nessuno sveglio a guardarlo (vedi sotto) |

### Le tre reti di sicurezza, tutte nel codice

**Nessuna catena.** Ciò che nasce da una regola non è un innesco: la fotografia scattata da un piano lanciato da una regola non ne fa scattare un'altra. Senza questo divieto basterebbe «arriva un'immagine → scatta una foto» per riempire una casa di fotografie a ciclo continuo.

**Pausa minima per regola**, dieci minuti di default: chi resta davanti alla telecamera non fa fare la spola al robot.

**Fascia oraria**, con la mezzanotte gestita. «23:00–06:00» è l'unica fascia che interessa davvero, ed è quella che un confronto ingenuo sbaglierebbe.

### Due cose imparate qui

**L'email è il primo canale in uscita.** Password per app in un `.env` fuori dal database, destinatario nelle impostazioni, limite di venti messaggi al giorno. Il testo dice **«guarda questa foto», mai «è caduta»**: le specifiche dichiarano che questo non è un rilevatore di cadute (§9), e la parola scelta nel messaggio è dove quella promessa si mantiene o si tradisce.

**Le capacità della piattaforma non sono a disposizione della voce.** Un modello locale che durante una chiacchierata decide di scrivere a qualcuno è un rischio che non vale la pena correre: sono disponibili ai piani, che li scrive una persona.

---

## M11 — Telepresenza

Il codice è una chiamata sola (`startTelepresence`). Il lavoro è tutto altrove, ed è per questo che sta per ultima: **non tocca l'architettura**, e i suoi ostacoli sono amministrativi, non tecnici. Può saltare la fila in qualunque momento se serve per una dimostrazione — è il pezzo che fa più effetto.

| | Cosa | Come si verifica sul campo |
|---|---|---|
| **M11.1** ✅ | Prerequisiti: account e contatti temi, e che il launcher 16405 la supporti. Chiamata in uscita verso un contatto | **Fatto.** Il launcher la supporta e i contatti ci sono (due). «Chiama Roby» → risposta dopo 5 s, chiamata di 39 s. L'ostacolo che temevo — nessun contatto — non c'era |
| **M11.2** ✅ | Chiamata **in entrata**: rendere visibile quello che non possiamo decidere | **Fatto, ma diverso da come era previsto.** L'SDK **non espone nessun modo di rispondere o rifiutare** — niente `answer`, niente `reject`: chi decide è l'impostazione di temi. Quello che si può fare è osservare: `OnTelepresenceEventChangedListener` distingue entranti e uscenti, e il robot ora segnala `call_started` e `call_ended` con la direzione. Il campo `events` del robot, vuoto dal primo giorno, si riempie |

> **Il consenso cambia forma, non sparisce.** Non potendo mettere una porta davanti alla risposta, resta la cosa che serve a chi vive in quella casa: **sapere che è successo, quando, e in che verso**. Ogni chiamata finisce fra gli eventi del dispositivo, visibile nella sua scheda. Chi può chiamare il robot da fuori è deciso dai contatti temi e dalle impostazioni di risposta automatica: **quelle vanno guardate, e sono fuori da questo sistema**.

**Misurato durante la prima chiamata vera:**

- il **servizio sopravvive**: i battiti hanno continuato a partire per tutta la durata della chiamata, mentre il launcher teneva lo schermo. Non è scontato ed è quello che rende `end_call` utile da remoto;
- **a voce non si riattacca**: durante la chiamata il launcher si prende il microfono e la wake word non arriva più all'app — quaranta secondi senza che una sola frase ci raggiungesse. La chiamata finisce quando riattacca l'altro, o dall'interfaccia del robot;
- `end_call` resta quindi una capacità **della piattaforma verso il robot**: raggiungibile da «Esegui ora», da un compito o da una regola. Riattaccare da remoto è l'uso vero, non un ripiego.

**Chi c'è dall'altra parte è il problema, non la chiamata.** La telepresenza di temi va verso contatti temi, non verso un numero di telefono: il medico dovrebbe avere un account temi, e non ce l'ha. Il caso che funziona davvero è *«chiama mia figlia»*, con la figlia che ha l'app sul telefono.

**La versione più utile è quella al contrario.** Non il robot che chiama, ma **la figlia che chiama il robot** e il robot che risponde: serve a «vado a vedere come sta la mamma» senza che la mamma debba fare niente, che è esattamente la popolazione per cui il sistema esiste. Ed è la prima questione di consenso vera del progetto — una telecamera che si accende in casa di qualcuno su richiesta remota. Deve essere visibile mentre succede, revocabile, e accettata; a meno che la persona non abbia deciso diversamente in anticipo, e quella decisione va registrata.

**Da dichiarare nei limiti:** il flusso video passa dai server di temi. È l'unica cosa in tutto il sistema che esce di casa. Non è una contraddizione — una videochiamata *deve* uscire di casa — ma smette di essere vero che niente lascia questa rete.

**Da verificare:** cosa succede alla telecamera durante una chiamata. Presumibilmente `capture_image` fallisce, ed è un caso che i piani devono saper gestire.

*Stima: mezza giornata di codice, più i prerequisiti amministrativi che non dipendono da noi.*

---

## M12 — MCP: aprire l'agente ai sistemi di qualcun altro ✅

**Cosa fa entrare.** La piattaforma diventa un **client MCP**: si collega ai server configurati, ne legge gli strumenti e li aggiunge alla lista che già costruisce dai manifest dei dispositivi. Il modello non vede la differenza fra «vai in cucina» e «quali farmaci prende il signor Rossi»; la piattaforma sì, ed è lei a instradare gli uni al robot e gli altri al server MCP.

Resta valida la separazione decisa in fase 1: **MCP per ciò che non è un agente fisico.** I dispositivi continuano a dichiararsi con un manifest — è già una tool definition, con vincoli che MCP non saprebbe esprimere, come l'enum delle location reali di *quella* mappa.

### La differenza che costringe a cambiare qualcosa

Gli strumenti dei dispositivi e quelli MCP hanno **due cicli di esecuzione diversi**, e non è un dettaglio:

- una capacità del robot esce, viene eseguita altrove, e torna come esito su `/continue`. Il modello ha già finito il suo turno;
- uno strumento MCP viene eseguito **sulla piattaforma** e restituisce dati **che il modello deve leggere** per formulare la risposta.

Il secondo caso richiede un **secondo giro dal modello** — chiama, riceve il risultato, risponde — che oggi non esiste: `decidi()` è a colpo singolo. È il vero cambiamento strutturale di questa milestone, e porta con sé un vincolo misurato: due chiamate al modello locale sono circa sei secondi, contro gli otto di timeout del robot. O si allarga quel budget, o il robot deve dire «un momento» e continuare ad aspettare.

### Quanto costa davvero

| Costo | Peso |
|---|---|
| **Spazio nel prompt** | **Il più alto, e il più sottovalutato.** Ogni server aggiunge strumenti alla lista, e i modelli piccoli peggiorano man mano che cresce. Su gpt-oss-20b la fragilità è già misurata: una sola `tool_call` per turno, argomenti inventati per capacità che non ne hanno. Passare da sei strumenti a trenta non è gratis |
| Ciclo a due giri | Una giornata di lavoro, più la revisione dei timeout del robot |
| Prima dipendenza vera | Il progetto ha tenuto solo fastapi/uvicorn/pydantic. L'SDK MCP porta dentro un protocollo intero: non è fatale, ma è un confine che si attraversa una volta sola |
| Operativo | Ogni server MCP è un processo da tenere vivo e da riavviare. Sulla stessa macchina che oggi si addormenta dopo un minuto |
| Credenziali | Un server MCP con accesso alla posta è un posto nuovo dove vivono delle credenziali |

**Il collaudo che decide se ha senso** è stato fatto per primo, con `tools/bench_degrado_tool.py`: le undici frasi del banco, le capacità vere, e un numero crescente di strumenti finti ma verosimili — calendario, meteo, posta, domotica — cioè quello che porterebbero dei server MCP veri.

| strumenti | giuste | latenza |
|---|---|---|
| 9 | 10/11 | 1,4 s |
| 17 | **11/11** | 1,5 s |
| 25 | 10/11 | 1,6 s |
| 33 | **11/11** | 1,7 s |

**Nessun degrado.** L'unico errore — «accompagnami dove si dorme», la frase più difficile del banco — compare a 9 e a 25 ma non a 17 e a 33: è rumore, non un effetto della lunghezza. La latenza cresce di tre decimi su ventiquattro strumenti in più. Il timore era infondato, e adesso lo sappiamo invece di supporlo.

*Il collaudo si ferma a 33 strumenti, che è la zavorra disponibile. Con molti server collegati vale la pena rifarlo — e il rischio più probabile non è il numero ma la **somiglianza**: due strumenti che fanno quasi la stessa cosa confondono più di venti che fanno cose diverse.*

### Per le medicine, però, MCP non è la risposta

Oggi «cosa prendo la mattina» funziona con una nota nella base di conoscenza, e funziona bene: risponde dalle note e **ammette di non sapere** quando la nota non copre la domanda. Per i farmaci di una persona in una casa, MCP sarebbe strettamente peggio — più pezzi in movimento, più latenza, più modi di rompersi, per dei dati che stanno in dieci righe.

**MCP si ripaga al confine con il sistema di qualcun altro:** quando i dati sono troppi per stare nel prompt, quando cambiano spesso perché li aggiorna qualcun altro, o quando non devono essere copiati fuori dal loro sistema di origine. Una cartella di una struttura assistenziale è quel caso. Una nota su una casa no.

### Leggere sì, scrivere con prudenza

Vale la pena tenere separate le due metà:

- **leggere** da un sistema esterno è a basso rischio, ed è dove MCP dà il massimo;
- **scrivere** — mandare una mail, aggiornare una cartella — è un'azione, e le azioni hanno un solo posto in cui vengono autorizzate ed eseguite.

Per l'email in particolare: **non** darei al modello conversazionale uno strumento «manda una mail». Mandare un avviso è un'azione di una regola (M10.3), con destinatari fissi e un limite di frequenza, non qualcosa che un modello da venti miliardi di parametri decide durante una chiacchierata. MCP per la posta torna utile nel verso opposto — *leggere* se è arrivato qualcosa — che è a rischio quasi nullo.

### Dove sta nel piano

**Dopo M10**, perché le regole sono il posto dove una lettura esterna diventa utile: una condizione può interrogare un sistema prima di far partire un piano. E perché M10 introduce già le azioni verso l'esterno, con le cautele che servono anche qui.

**Salta la fila** se arriva un'integrazione vera da un'organizzazione — un partner, una struttura: a quel punto MCP non è una funzione in più, è ciò per cui la piattaforma esiste.

**Solo il lato client.** L'idea di far diventare la piattaforma anche un *server* MCP — per interrogarla da Claude Desktop — è stata scartata da Roberto: interessa consumare strumenti esterni, non esporre i propri.

**Una mossa preparatoria, che costa quasi niente:** montare l'elenco degli strumenti in modo che possa avere **più di una sorgente**. Oggi ne ha già due (i manifest dei dispositivi e le capacità della piattaforma), quindi metà del lavoro è fatto da M10.1 — un tool MCP diventa una capacità della piattaforma come `send_email`, e il meccanismo per usarlo **esiste già**.

### Come è andata

**Fatto.** Client MCP su trasporto stdio, senza dipendenze: il protocollo, per la parte che serve, sono tre chiamate — `initialize`, `tools/list`, `tools/call`.

La divisione fra lettura e scrittura è diventata la regola che decide **dove finisce uno strumento**:

- **lettura** → nell'elenco che il modello vede a ogni frase, con il secondo giro. Senza, un tool di lettura chiuso dentro un piano restituirebbe dati che non arrivano a nessuno;
- **scrittura** → capacità della piattaforma, disponibile ai piani e non al modello, esattamente come `send_email`.

Provato con un server minimo (`tools/mcp_prova.py`) che parla il protocollo davvero: il modello ha scelto lo strumento giusto per «che appuntamenti ho oggi?» e «qual è la farmacia di turno», e ha trasformato il risultato in una frase da dire. Nel frattempo `vai in cucina` continua ad andare al robot e la base di conoscenza a rispondere: **le quattro sorgenti convivono** — capacità dei dispositivi, capacità della piattaforma, note di casa, strumenti esterni.

**Il costo misurato:** 4,5 s contro 2,5 s di un giro solo. Il timeout di lettura del robot era a 8 s, fissato quando il giro era uno: portato a 20 s. Allungare *quello* è sicuro, perché la piattaforma spenta si riconosce dai tre secondi di connessione, che non cambiano — lì si aspetta solo qualcuno che sta davvero pensando.

**Il file `mcp.json` non c'è**, di proposito: resta `mcp.json.esempio`. Un server di prova con appuntamenti finti che rispondesse a una domanda vera sarebbe il peggior difetto che questo sistema possa avere.

---

## `ask` — la prima capacità che aspetta una persona ✅

Fin qui ogni azione era «spara e spera»: il robot fa, riferisce riuscito o fallito, si va avanti. `ask` rompe lo schema in due modi — **aspetta un essere umano**, e il suo esito **trasporta un dato** invece del solo esito.

Serve a due scenari che senza non stanno in piedi: accompagnare qualcuno assicurandosi che stia seguendo, e una visita guidata che a ogni tappa chieda se si vuole sapere di più.

### Prima il meccanismo, poi il codice

`robot.wakeup()` esisteva già — è la catena del tocco sullo schermo — quindi la domanda «funziona su 16405?» era **già risposta dal codice in produzione**. Ma `ask` chiede tre cose che quella catena non fa mai, e sono state misurate con una sonda usa-e-getta prima di scrivere la capacità:

| Incognita | Risposta misurata |
|---|---|
| Aprire il microfono **dopo** aver parlato | Sì: 21 ms fra il `COMPLETED` del TTS e la wake word sintetica |
| Che la risposta arrivi e resti nostra | Sì: intercettata, **non inviata** al modello come frase nuova |
| Cosa succede nel silenzio | **Niente.** Nessun evento ASR, mai. Né stringa vuota né errore |

L'ultima riga è quella che ha cambiato il codice: **senza un timeout nostro, un `ask` resta appeso per sempre**. Un accompagnamento si sarebbe piantato la prima volta che qualcuno si distrae.

### Due difetti trovati alla prima prova vera, non nella sonda

La sonda funzionava. La capacità, appena messa dentro un piano vero, no: **il robot mostrava la domanda a schermo senza pronunciarla**. Il log, con gli identificativi delle frasi, ha mostrato due cose distinte:

**Aspettavo la fine della frase sbagliata.** `Domanda` attendeva *un* `COMPLETED`, non **il suo**. Ha preso il primo che passava — la fine dell'annuncio d'arrivo — e ha aperto il microfono su una domanda mai pronunciata. `TtsRequest.getId()` esiste: ora ogni frase è riconoscibile, e se quella della domanda finisce con uno stato diverso da `COMPLETED` il passo **fallisce invece di ascoltare**. Registrare come silenzio della persona il silenzio di chi non ha sentito nessuna domanda sarebbe una bugia.

**Una `speak()` sopra un'altra le rovina entrambe.** L'annuncio d'arrivo e la domanda partivano a **202 ms** di distanza — per costruzione, non per caso: la domanda è il passo successivo dello stesso piano e arriva sempre addosso. temi chiudeva entrambe in poche decine di millisecondi senza dire nulla. Ora la domanda **aspetta che la bocca sia libera**. È la stessa lezione delle risposte troncate: la durata di una frase non si indovina, la si aspetta.

Nessuno dei due si vedeva nella sonda, perché lì la domanda era l'unica frase in volo.

### Come è andata

«Vai in cucina e chiedimi se ti ho seguito», sul robot, catena intera:

```
50:50.560  chiedo «Mi hai seguito?» [a-0007]
50:52.824  COMPLETED «Siamo arrivati in cucina.»   ← 2,3 s di attesa, poi
50:52.824  TTS «Mi hai seguito?»
50:54.418  COMPLETED «Mi hai seguito?»             ← 1,6 s: pronunciata davvero
50:54.418  domanda pronunciata → apro il microfono
50:54.427  è il nostro wakeup: non è l'utente che chiama
50:57.102  ASR: «siti ho seguito»                  ← risposta in 2,7 s
```

E in banca dati: `risposta_ricevuta {"action_id": "a-0007", "testo": "siti ho seguito"}`.

**Costo di un ciclo: circa 11 secondi** (4,4 di parlato, 6,4 di persona che risponde). Basta a decidere due cose lasciate aperte: nell'accompagnamento la verifica va **solo all'arrivo**, non a metà corridoio; in una visita, **una sola domanda per tappa**.

### Tre regole scritte nel codice

**Il silenzio è un fallimento, e ferma il piano.** Se a «mi segui?» non risponde nessuno, andare nella stanza dopo è la cosa sbagliata.

**Interpretare un «no» non spetta al robot.** Lui riporta la frase; decidere è della piattaforma, che vede l'intera sequenza. È il gancio su cui poggerà la visita guidata.

**Il nostro wakeup è marcato.** `WakeupOrigin` esisterebbe apposta, ma su 16405 arriva sempre `UNKNOWN`: ce lo ricordiamo noi. Senza, la domanda del robot passerebbe per la strada dell'utente e farebbe scattare `segnalaWakeWord()`, che per un secondo e mezzo trasforma un `ABORT` di navigazione in «interrotto dalla wake word» — il robot che chiede «mi segui?» maschererebbe un fallimento vero come una scelta della persona. E se quel wakeup non producesse l'evento, il contrassegno viene disdetto: un robot che smette di rispondere al proprio nome sarebbe il peggior modo di fallire.

### Una cosa da tenere a mente per la visita guidata

L'ASR ha consegnato **«siti ho seguito»** per «sì, ti ho seguito». Le risposte brevi in italiano si sfaldano, e un confronto ingenuo su `"sì"` non le riconoscerebbe. Interpretarle è lavoro del modello, non di una `if` — cosa che il disegno già prevede, ma è bene sapere **perché**.

---

## La presenza c'era ✅

Per mesi tre documenti hanno affermato che **il launcher 16405 non ha la people detection**, e uno lo dichiarava «verificato sul campo». `Presenza.kt` era stato cancellato di conseguenza, e la metà proattiva del sistema dichiarata sospesa in attesa di un aggiornamento del launcher e della licenza che ne consegue.

**Era falso.** Il temi vede benissimo:

```
★ stato rilevazione → DETECTED
★ dati: rilevato=true distanza=1,29m angolo=-0°
★ dati: rilevato=true distanza=1,05m angolo=-0°
★ dati: rilevato=true distanza=0,54m angolo=0°
★ stato rilevazione → LOST → IDLE
```

Ventuno eventi, con distanza e angolo, mentre una persona si avvicina e se ne va.

### Tre no-op impilati, tutti che rispondono «riuscito»

| Anello | Cosa faceva |
|---|---|
| `setDetectionModeOn(true, 0f)` | **niente.** Serve una distanza > 0: con `2.0f` si accende. La versione senza distanza equivale a zero |
| permesso `SETTINGS` | **negato** — e senza, la chiamata è un no-op silenzioso |
| metadata `PERMISSIONS` | **assente dal nostro manifest** — quindi il permesso non si poteva nemmeno chiedere |

Il terzo è il più insidioso: `requestPermissions()` tornava senza errore e scriveva soltanto in logcat *«There is no valid permission in metadata»*. Un messaggio che esiste, dice esattamente la verità, e non lo legge nessuno perché la chiamata sembra riuscita.

La correzione è **una riga di manifest**, un permesso concesso toccando lo schermo del robot, e una distanza diversa da zero.

### Perché l'errore è durato mesi

L'osservazione di allora era **corretta**: non arrivava nessun evento. È la deduzione che era sbagliata — «non succede niente» → «il launcher non ce l'ha». Da fuori, tre no-op impilati e una funzione assente sono **indistinguibili**.

Ciò che mancava era una sola lettura: `detectionModeOn`. Senza, *«non si è accesa»* e *«è accesa e non vede nessuno»* hanno lo stesso aspetto. Il giorno in cui quella lettura è stata fatta, la diagnosi è arrivata in cinque minuti — e la sonda che l'ha fatta interrogava anche kiosk, permessi, modalità privacy e `Mode`, cioè tutto ciò che *poteva* spegnerla, invece del solo sospettato.

**Regola che vale oltre questo caso:** quando un'API attraversa un confine fra processi e non restituisce errori, l'unica prova di funzionamento è **rileggere lo stato**. Il valore di ritorno dice che il messaggio è partito, non che qualcuno l'ha ascoltato.

E una seconda, più scomoda: quella conclusione non verificata **ha guidato le priorità**. La OAK-D è stata messa per prima anche per «restituire quello che il launcher ci ha tolto». La scelta è stata comunque giusta per l'altro motivo — metteva alla prova l'idea dei dispositivi intercambiabili — ma per mesi metà della motivazione era aria.

### Un abbaglio nel mentre, che vale la pena ricordare

Durante la diagnosi ho scritto — nel codice, in un commento — che temi aveva «ritirato dall'API pubblica proprio i metodi che dicono in che stato si trova il robot», dopo che `robot.isDetectionModeOn` dava `Unresolved reference`. Falso anche questo: `javap` mostra la **faccia JVM** di una libreria Kotlin, e la proprietà `detectionModeOn` lì si chiama `isDetectionModeOn()`. Il nome giusto in Kotlin c'era sempre stato.

Due conclusioni sbagliate nello stesso pomeriggio, entrambe della stessa forma: **una misura vera, letta attraverso un'ipotesi non controllata**.

---

## Il codice che durava un mese ✅

Il codice di accoppiamento valeva **trenta giorni**, e la motivazione scritta nel piano suonava solida: serve una volta sola, stringerlo non protegge granché e garantisce solo che sia scaduto il giorno in cui serve.

Era vera **della prima versione**, che durava quindici minuti *e si rigenerava a ogni avvio della piattaforma*: chi si annotava il codice se lo ritrovava morto senza aver fatto niente, e il primo accoppiamento reale fallì così. Il rimedio però furono **due cose insieme** — smettere di rigenerare, e allungare a trenta giorni — e solo la prima era necessaria. Il merito del primo rimedio è finito scritto accanto al secondo.

### Cosa il codice protegge davvero

Sei cifre, e **vale una volta sola** — `consuma_codice_pairing()` lo marca come usato. Ma chi lo indovina non entra in una stanza: ottiene una **API key valida**, cioè diventa un dispositivo legittimo, con tutto quello che un dispositivo può fare in casa di qualcuno.

Un milione di combinazioni provate a raffica si esauriscono in minuti. Quindi:

| Rimedio | Quanto riduce |
|---|---|
| 30 giorni → 24 ore | trenta volte |
| limite ai tentativi | qualche ordine di grandezza |

**La scadenza non era la difesa che contava.**

### Due contatori, per due minacce

- **Per chiamante**, stretto: cinque errori e quell'indirizzo aspetta un quarto d'ora. Chi digita a mano ne sbaglia uno o due, non cinque.
- **Complessivo**, come rete di sicurezza: venti errori da chiunque nella stessa finestra e l'accoppiamento si chiude per tutti. Senza, il primo contatore non difende da niente — basta un indirizzo nuovo ogni cinque tentativi, cosa che sulla propria LAN è banale.

Il secondo **può bloccare un accoppiamento legittimo**, ed è una scelta: in una casa si accoppia un dispositivo ogni molti mesi, mentre un attacco in corso è la situazione in cui si vuole che il sistema si chiuda invece di restare gentile.

Provato sulla piattaforma vera: cinque `403`, poi `429 Troppi tentativi. Riprova fra 15 minuti.`

### Il difetto che ha trovato il test, non io

Scritto il contatore, avevo aggiunto un commento: *«un accoppiamento riuscito azzera solo il contatore di chi è entrato, non quello complessivo»*. Il test corrispondente è fallito.

Il totale lo ricavavo **sommando** le liste per chiamante, quindi azzerare un chiamante scalava anche il totale: chi avesse sbagliato diciannove volte prima di indovinare si sarebbe portato via diciannove tentativi dal conto comune. Il commento descriveva l'intenzione, il codice faceva un'altra cosa. Ora il contatore complessivo è tenuto a parte.

**Vale la pena notare come è emerso:** non da una prova sul campo, ma dall'aver scritto un test *sulla frase che avevo appena scritto nel commento*. Un commento che spiega perché una cosa è fatta così è anche l'elenco delle cose da verificare.

---

## La piattaforma sa dov'è il robot ✅

Un'ora, e ha scoperchiato un difetto più vecchio di sé.

La piattaforma conosceva la posizione del robot **solo di sbieco**, come esito di un'azione: se qualcuno lo spingeva a mano, se lo muoveva il fast-path locale, o semplicemente all'avvio, il dato non esisteva. Adesso viaggia nel battito.

### Il difetto trovato per strada

`BattitoRequest` dichiarava già `location`, `battery` e `charging` — campi propri del battito, non dentro `state`. Ma il gestore faceva `store.aggiorna_stato(device_id, richiesta.state)`, e **il robot non ha mai mandato un `state`**.

Quindi `stato_corrente` era **sempre vuoto**: la sezione «Adesso» della pagina del dispositivo non mostrava nulla, e nessuno se n'era accorto perché una sezione vuota assomiglia molto a una sezione che non ha niente da dire. Batteria e carica arrivavano da mesi e venivano buttate a ogni battito.

### Tre decisioni, tutte sulla stessa cosa

**È una posizione ricordata, non misurata**, e si comporta di conseguenza: nulla appena il robot si muove, nulla se il viaggio fallisce. A metà corridoio la stanza di partenza non è un'approssimazione, è una bugia.

**Il nullo viaggia esplicito, mai omesso.** «Non lo so» distingue un robot in corridoio da uno che non ha ancora detto niente — e arriva fino al prompt, dove il modello riceve l'istruzione di dirlo con franchezza invece di indovinare. Tacere la riga lo lascerebbe libero di ricostruire la stanza dalla conversazione, che è precisamente il difetto che questo progetto insegue da mesi.

**Non è una capacità, ed è il punto.** «Dove sei?» e «quanta batteria hai?» non hanno bisogno di uno strumento: la risposta è già in casa. Nel prompt costa qualche decina di token e toglie al modello un'occasione di sbagliare — un tool in meno da scegliere, un giro di rete in meno.

### Più un evento e una riga di registro

`arrivato` parte **subito** all'arrivo, senza aspettare i venti secondi del battito: una regola che reagisce a un arrivo non può avere venti secondi di ritardo. Nasce dall'esecutore e non dall'esito dell'azione, perché **succede anche senza azione** — il fast-path locale muove il robot senza `action_id`, e a rete staccata la posizione non sarebbe mai arrivata.

Nel registro finisce **solo il cambio** di stanza, non ogni battito: `posizione: cucina → sconosciuta`. Un battito ogni venti secondi renderebbe il registro illeggibile proprio quando serve rileggerlo.

Provato con un battito sintetico contro la piattaforma vera, marcato `busy` per non consumare compiti in coda.

---

## Cinque capacità nuove, e la presenza che torna ✅

`set_volume`, `tilt_head`, `turn_by`, `start_detection`, `stop_detection`. Da 9 a **14 capacità**.

### La presenza, con due interruttori invece di uno

`Presenza.kt` era stato cancellato su una diagnosi sbagliata. Torna, e con una separazione che prima non c'era: **l'evento** `person_detected` verso la piattaforma e **l'innesco d'ascolto** sono due cose distinte che si spengono separatamente. Qualcuno può volere che la piattaforma sappia chi passa senza che il robot attacchi bottone.

Tre livelli di spegnimento, tutti chiusi di partenza:

1. il permesso `SETTINGS` di temi, da concedere a mano;
2. `start_detection`, che parte **spento** — una telecamera che guarda da sola all'accensione è ciò che nessuno vuole in casa;
3. l'interruttore *Presenza* nella schermata di configurazione, per l'innesco d'ascolto, **predefinito a spento**.

L'evento porta lo **stesso nome che usa la OAK-D**, di proposito: una regola scritta per la telecamera vale sul robot senza cambiare una riga.

### Provata sul campo il 24 agosto, e due difetti che si vedono solo lì ⚠️

Funziona per intero, misurato: ci si avvicina, il microfono si apre da solo, si parla senza wake word.

```
06:56:22  presenza: apro il microfono
06:56:26  Ho sentito: "Ciao come va"
06:56:31  ← "Ciao! Va tutto bene, grazie. E tu?"
```

E le volte in cui il microfono **non** si apre sono quelle giuste — a 0,8 m mentre il robot stava ancora pronunciando la risposta, la presenza viene vista e l'ascolto saltato.

Ma non funzionava, e la ragione per cui non si capiva perché è la parte che vale la pena ricordare. **Il rilevamento riparte spento a ogni riavvio dell'app**, e installando tre versioni in una mattina si spegne tre volte. Fin qui è il progetto che fa il suo mestiere. Il problema era un altro: il codice apriva il microfono **oppure taceva**, senza `else`. Con la casella accesa e la telecamera spenta, «non si è accorto di me» e «se n'è accorto e ha deciso di tacere» erano **la stessa identica assenza di righe**. Adesso ogni ramo ne lascia una, e la casella *Presenza* compare finalmente anche nella riga «Ascolto:», da cui mancava — cioè proprio dove si andava a controllare se l'opzione avesse preso.

E il registro del robot esce ora anche in Logcat (`DomusMind.Registro`): una funzione che si innesca **avvicinandosi al robot** non si può collaudare leggendo un pannello che sta sullo schermo del robot.

**Due cose restano aperte.**

*Il robot scrive di aver sentito «Ehi temi» quando nessuno l'ha detto.* Aprire il microfono per conto nostro avvia la conversazione di temi, e l'SDK fa scattare la callback della wake word 29 ms dopo. Cosmetico quasi del tutto — ma quella callback chiama anche `segnalaWakeWord()`, e per un secondo e mezzo un fallimento di navigazione verrebbe attribuito a «interrotto dall'utente». È un registro che afferma un fatto non avvenuto, su cui poi qualcuno si baserà.

*Sotto gli 80 centimetri la sagoma si perde.* A 1,1 m il rilevamento tiene undici secondi; a 0,7 m cade dopo mezzo secondo, due volte su due. Quando si perde, il contatore interno si azzera e il fotogramma dopo riapre il microfono: chi si avvicina molto e resta lì può far riaprire l'ascolto a ripetizione. Oggi lo salva la guardia sull'«occupato», ma è una copertura, non un rimedio. I due rimedi veri sono alzare la distanza di rilevamento oltre i due metri attuali e mettere un intervallo minimo fra due inneschi — la stessa idea della `pausa_minuti` delle regole.

### I permessi escono da `adb`

`PermessiTemi` e un pulsante nella configurazione. Fin qui li avevo concessi io da riga di comando: **dopo un ripristino del robot nessuno saprebbe come rifarlo**, e le funzioni che ne dipendono tornerebbero a tacere senza dire perché. Un permesso che si concede solo da `adb` è una funzione che non esiste.

### La guardia di movimento guardava la cosa sbagliata

`tilt_head` e `turn_by` venivano **scartati entrambi**: sono di categoria `movement`, e la guardia esige un verbo di spostamento nella frase — «guarda per terra» e «girati» non ne hanno.

La guardia però difende da una cosa precisa: **il robot che parte per la casa** su una frase di cortesia, misurato sul banco (`follow_me` chiamato su «come ti chiami?»). Girarsi sul posto e inclinare la testa lasciano il robot esattamente dov'è: non può perdersi né andare addosso a nessuno.

Il criterio giusto è **la conseguenza, non la categoria**. `MOVIMENTI_SUL_POSTO` è un elenco di nomi scelti a uno a uno, non una categoria che si allarga da sola — e un test verifica che resti corto, perché è un'eccezione a un controllo di sicurezza.

### Descrivere non basta: bisogna dire il segno

Prima prova, `tilt_head`: **«alza lo sguardo» → −30 gradi**. Guarderebbe per terra.

La descrizione diceva «da -30 (guarda il pavimento) a 55 (guarda in alto)» — corretta e inutile. Riscritta con le parole in chiaro — *«per guardare IN BASSO usa un numero NEGATIVO, per guardare IN ALTO un numero POSITIVO»* — il modello azzecca tutte e quattro le formulazioni provate.

È la terza volta che vince lo stesso rimedio: dopo l'orologio che inventava le date e la posizione riscritta a modo suo, **al modello va detta la cosa, non descritta**.

---

## «Sono in home base», ovunque si trovasse ✅

Segnalato dal campo: robot in cucina, «torna alla base», fermato subito dopo la partenza, e alla domanda *«dove sei?»* risponde **«sono in home base»**.

Il registro lo data al secondo:

```
21:01:05  arrivato cucina
21:04:56  «torna a ricaricarti» → goto_home()
21:05:07  posizione: cucina → home base      ← 11 s dopo la partenza
21:05:22  «dove sei adesso» → «Sono in home base»
21:06:27  arrivato home base                 ← l'arrivo VERO
```

### La prima diagnosi era elegante e falsa

Da quei dati avevo concluso: **`getPosition()` riporta la destinazione**. Tornava con tutto — undici secondi dopo il comando, ottanta prima dell'arrivo — e ci ho riscritto sopra la regola, facendo tacere il sistema dopo ogni navigazione.

Avevo **un solo campione**. Con la sonda sul robot vero:

```
07:52:46  x=0,00  y=0,00        alla base
07:54:59  goTo soggiorno → complete    ← arrivato in soggiorno
07:55:01  x=0,00  y=0,00               ← posizione ancora zero
```

**`getPosition()` restituisce sempre `0,0,0`.** Non riportava la destinazione: non riportava niente. E poiché l'origine dista 25 cm dal punto «home base», la stanza dedotta era **sempre** «home base» — in cucina, in soggiorno, dovunque.

### Perché era rimasto invisibile

Il collaudo l'avevo fatto con il robot **parcheggiato alla base**: l'unico posto della casa in cui una funzione che risponde sempre «home base» dà la risposta giusta. Avevo scelto per la verifica il caso in cui il guasto non si vede.

È la quarta volta in questo progetto che uno **strumento di misura sbaglia in silenzio** — i modelli della OAK-D dichiarati assenti, la rilevazione di presenza data per impossibile, la sonda che chiamava `.split()` su un `Path` — e ogni volta la conferma era arrivata dal caso più comodo.

### Il listener funziona dove il getter no

`OnCurrentPositionChangedListener` è un percorso diverso dentro il launcher, e consegna coordinate vere un paio di volte al secondo:

```
07:59:28  x=4,32  y=-2,60
07:59:30  x=3,63  y=-1,37
07:59:33  x=3,61  y=-0,03      ← arrivato
07:59:22  getPosition(): 0,0   ← nello stesso momento
```

Parla **solo quando la posizione cambia** — nessun costo a robot fermo — e si muove **anche quando nessuno ha ordinato niente**. Verificato spingendo il robot a mano dal corridoio alla cucina:

```
08:25:18  home base → corridoio  (x=3,63 y=-0,10)   ← arrivato normalmente
08:25:38  corridoio → cucina     (x=4,48 y=-2,31)   ← la spinta
          dichiaro: cucina  (ricordo=corridoio)
```

Il ricordo diceva ancora «corridoio» e la misura ha vinto. Era la domanda aperta del disegno, ed è chiusa.

⚠️ **Con un ritardo, però:** la stanza si ricalcola solo al battito, ogni venti secondi. Le coordinate arrivano subito ma nessuno le guarda fino al giro dopo — ed è esattamente il motivo per cui la prima prova sul campo aveva fatto credere che lo spostamento a mano non funzionasse.

Una trappola in coda: appena agganciato, il listener consegna una volta `0,0,0`. Accettarlo significa che **dopo ogni riavvio dell'app il robot si dichiara alla base ovunque sia** — la stessa bugia in formato ridotto. Lo zero esatto si scarta: un'odometria vera non atterra su tre zeri, e un robot davvero sull'origine viene riconosciuto al primo aggiornamento successivo.

### La carica come prova di posizione

Al riavvio dell'app il listener non ha ancora parlato, e la risposta onesta è «non lo so». Ma **il caso più frequente si sa lo stesso**: se il robot sta caricando è agganciato alla base, perché su temi non si carica in nessun altro modo.

È una prova **indipendente dall'odometria** — la corrente c'è o non c'è — e copre la situazione tipica di un'app riavviata su un robot parcheggiato. Acceso altrove resta un onesto «non lo so» finché non si muove di un centimetro, che è il compromesso giusto: si recupera il caso comune senza inventare nulla sugli altri.

Il nome della base viene da `SdkConstants.LOCATION_HOME_BASE` e viene comunque cercato fra le location vere della mappa, così se cambiasse non si finirebbe a dichiarare una stanza inesistente.

⚠️ Il segnale giusto è `robot.batteryData.isCharging`, **non** `dumpsys battery`: quest'ultimo descrive il tablet, che è alimentato dal telaio del robot e risulta «AC powered» anche fuori dalla base.

### Quattro fonti, e la posizione ha cominciato a oscillare

Da lì ho costruito la regola: il ricordo dell'arrivo, la misura sulla mappa, l'euristica della carica, il battito. Ognuna aggiunta per chiudere un caso rimasto aperto dalla precedente. Il risultato, misurato a robot **immobile**:

```
09:02:06  corridoio → sconosciuta
09:02:12  sconosciuta → corridoio     ← 6 secondi dopo, nessuno si è mosso
09:02:31  corridoio → sconosciuta
```

Non era un difetto da correggere in un punto: erano quattro verità che correvano insieme, e vinceva quella che arrivava ultima. Ogni fonte, presa da sola, era ragionevole.

### Il disegno che ha chiuso la questione

L'ha dettato Roberto, dopo che avevo speso troppo tempo a rattoppare il mio:

> «Quando l'applicazione riparte verifichi se si ricarica: se sì dici che sei nella home base, altrimenti posizione sconosciuta. Quando ti stai spostando dici sempre che sei in movimento. Quando sei arrivato aggiorni la posizione in base al goal di navigazione se raggiunto con successo; se il goal fallisce dici che non sai dove sei. Non comunichi la posizione durante l'heartbeat.»

Quattro momenti, una scrittura ciascuno, nessuna deduzione:

| momento | posizione |
|---|---|
| l'app riparte in carica | `home base` |
| l'app riparte altrove | sconosciuta |
| parte una navigazione | `in movimento` |
| arriva (`COMPLETE`) | la stanza del goal |
| il viaggio fallisce o viene interrotto | sconosciuta |

**Il listener di odometria è stato tolto**, insieme alla lettura della mappa e alle soglie di distanza: erano la fonte che permetteva di accorgersi di uno spostamento a mano, ed è il caso che il disegno rinuncia volutamente a coprire. Costava quattro fonti in conflitto per un evento che in casa capita di rado, e che comunque si corregge da sé al primo comando di movimento.

`Dove` è un `sealed interface` con tre soli valori — `In(stanza)`, `InMovimento`, `Sconosciuta` — e un unico punto di scrittura, `cambiaDove()`, che comunica alla piattaforma nell'istante in cui cambia invece che entro venti secondi. **È l'unica ragione per cui adesso non può oscillare:** non c'è nessun altro che possa scrivere quel valore.

`in movimento` non è «non lo so»: è uno stato suo. Un robot fra due stanze non è da nessuna parte adesso, ma lo sarà fra poco, e chi lo interroga merita di sentirselo dire.

⚠️ **Non lo si sentirà quasi mai a voce**, e non è un difetto: dire «Ehi temi» **interrompe la navigazione** — misurato, `abort` 263 ms dopo la wake word. Nel momento in cui glielo chiedi, il robot non si sta più spostando. Lo stato serve alla piattaforma, dove lo leggono regole e piani.

### La cura ha aperto un buco, e ci sono cascato dentro io

Togliere la posizione dal battito ha chiuso l'oscillazione e ne ha aperta un'altra, più silenziosa. **Lo stato dei dispositivi vive in memoria del processo**: un riavvio della piattaforma lo azzera. Per la batteria non è un problema — torna al primo battito, venti secondi. Per la posizione sì, perché il robot la dichiara in quattro momenti soli, e nessuno di quei quattro deve per forza ricapitare: un robot fermo alla base può restarci tutto il giorno.

Scoperto riavviando la piattaforma due volte per un'altra ragione. Da quel momento, alla domanda «dove sei» il robot rispondeva «non so dire in che stanza mi trovo» — **fermo alla base, e sapendolo benissimo lui**. Il difetto non era in nessuna delle due scelte: era nel loro incontro, e nessuna delle due era sbagliata da sola.

**Il rimedio: il battito ripete, non ricalcola.** La posizione torna a viaggiare nel battito, ma presa dalla variabile che la macchina a stati ha già scritto — nessuna lettura della mappa, nessuna deduzione. Ripetere duecento volte «cucina» non fa oscillare niente; era il *ricalcolo* a farlo. La macchina a stati resta l'unica a decidere, il battito fa da ripetitore.

Una sottigliezza che il codice deve tenere ferma: **campo assente, campo a `null` e campo con un valore sono tre cose diverse.**

| il dispositivo | significa | si fa |
|---|---|---|
| dichiara `cucina` | so dove sono | si prende |
| dichiara `null` | **so di non saperlo** | si prende, ed è giusto perdere la stanza di prima |
| non dichiara niente | non parlo di posizioni (la OAK-D) | si conserva quella che c'era |

In Python i primi due arrivano identici — `None` — e si distinguono solo da `model_fields_set` di pydantic. Se quella distinzione saltasse, ogni battito della telecamera cancellerebbe la posizione del robot: un difetto che non somiglierebbe per niente alla sua causa. Per questo è coperto da prove sue (`tests/test_battito_posizione.py`).

Verificato sul campo: piattaforma riavviata senza toccare il robot, e dopo pochi secondi

```
18:16:02  [temi-d2f15f2b] posizione appresa: home base
```

Quella riga è l'altra metà della correzione. `aggiorna_stato` registrava solo i *cambi*, quindi taceva proprio nel momento in cui serviva — la prima volta dopo un avvio. Adesso lo dice, e a ogni riavvio si legge in una riga se la piattaforma sa dove sono i dispositivi, e in quanto tempo l'ha riimparato.

### Lo stato va dopo lo storico, non nel prompt di sistema

Ultimo pezzo, ed è di prompt e non di Kotlin. Con la posizione corretta il robot rispondeva ancora «sono in soggiorno» — perché due minuti prima l'aveva detto, e quella frase era nella conversazione mentre lo stato stava in cima, molto più lontano.

`costruisci_messaggi()` mette adesso lo stato in un messaggio di sistema **dopo lo storico** e appena prima della domanda. A parità di parole, l'ultima cosa letta pesa di più — lo stesso motivo per cui alle persone si ripete la cosa importante alla fine.

```
«dove sei»        → «Sono in soggiorno.»                  ← resta nello storico
   posizione → sconosciuta
«Dove sei ora»    → «Non so dire in che stanza mi trovo.» ← prima diceva «soggiorno»
   posizione → in movimento
«dove sei adesso» → «Mi sto spostando.»
```

### Due cose imparate

**Il sistema aveva tre fonti e nessun modo di ammettere l'ignoranza.** Ogni volta che questo progetto ha sbagliato in modo grave — la parola «null» pronunciata, la detection dichiarata assente, la stanza inventata dal modello — la forma era la stessa: *qualcosa che non sa, e che invece di dirlo risponde lo stesso*.

**Una spiegazione che torna con i dati non è una diagnosi.** «Riporta la destinazione» spiegava tutti i numeri che avevo, ed era sbagliata. Serviva un secondo campione preso dove la prima ipotesi e la seconda dicono cose diverse — cioè a robot fermo in un'altra stanza, che è la misura che non avevo fatto.


## `set_speed`, e una categoria che non era quella giusta ✅

«Corri troppo, rallenta.» Da 14 a **15 capacità**: `piano`, `normale`, `veloce`, applicati **insieme** a navigazione (`goToSpeed`) e seguimento (`setFollowSpeed`) — chi dice «vai più piano» non sta distinguendo i due modi di muoversi.

Alla prima prova due frasi su quattro venivano **scartate**: «rallenta» e «non riesco a starti dietro» non contengono nessun verbo di spostamento, e la guardia sull'intenzione di movimento le rifiutava. L'avevo dichiarata `movement` perché *parla* di spostamenti — ma `set_speed` non muove niente, cambia un'impostazione. Con `system` la guardia non la riguarda più, e quella sul movimento vero resta intatta.

```
«Corri troppo, rallenta»      → set_speed(piano)
«Non riesco a starti dietro»  → set_speed(piano)
«Vai più veloce»              → set_speed(veloce)
«Come ti chiami?»             → risponde a parole
```

**È l'unica capacità che cambia il robot in modo duraturo:** resta piano finché qualcuno non lo rialza, anche dopo che chi l'ha chiesto se n'è andato. In una casa con una persona anziana è un bene — la si mette piano una volta — ma è diverso da tutte le altre, che cominciano e finiscono.

⚠️ Terza volta con la stessa trappola: `setGoToSpeed` non esiste in Kotlin, è la **proprietà** `goToSpeed`. `setFollowSpeed` resta un metodo perché restituisce un intero. È la faccia JVM di una libreria Kotlin, la stessa asimmetria di `getPosition` e `isDetectionModeOn`.


## Il volto ✅

L'interfaccia andava bene per sviluppare e per nient'altro: una riga di testo grande e un registro che scorre. Il volto è un interruttore in configurazione, **acceso di default**, che al posto del testo grande mette due occhi e una bocca che cambiano con quello che il robot sta facendo.

### Disegnato, non emoji

Il temi è Android 6.0.1 e il suo font emoji è quello del 2015 — le *blob*. Ogni emoji introdotta dopo esce come quadratino vuoto, e il repertorio sarebbe quello di undici anni fa senza speranza di aggiornarlo.

Il guadagno vero però non è il repertorio: è che così **l'umore è un numero**. La curvatura della bocca va da −1 a +1, l'apertura degli occhi da 0 a 1, e passare da un'espressione all'altra diventa un'interpolazione invece di una sostituzione di immagini. Aggiungerne una costa una riga.

### Nove espressioni, e la regola che le sceglie

| stato | volto |
|---|---|
| a riposo | calmo, sorriso lieve, sbatte le ciglia |
| ascolto | occhi spalancati, bocca piccola |
| pensiero | sguardo in alto di lato, grigio |
| parola | bocca che si muove mentre il TTS parla |
| movimento | occhi socchiusi |
| arrivato | sorriso pieno |
| guasto | perplesso, un occhio più stretto, arancio |
| batteria ≤ 15% | assonnato, ambra |
| alla base in carica | dorme, occhi chiusi, respira |

**Batteria e attività non sono la stessa cosa** — una dura ore, l'altra secondi — e mescolarle sullo stesso volto obbliga a sceglierne una a caso la prima volta che il robot si muove al dodici per cento. La carica quindi conta **solo a riposo**, e solo in due casi: alla base dorme, agli sgoccioli è assonnato. Fra il quindici e il cento non cambia niente: un robot progressivamente più contento mentre si ricarica è rumore, perché nessuno agisce sulla differenza fra sessanta e ottanta.

### Le scelte che non sono estetiche

**Niente tristezza.** Con una persona anziana una faccia triste non si legge «devo ricaricarmi»: si legge come un rimprovero, o chiede accudimento. Per la batteria c'è *assonnato*, per gli errori *perplesso*. Un repertorio mite e leggibile invecchia meglio di uno espressivo.

**Il testo resta.** Il volto dà il tono, la frase dà il contenuto: nessuna faccia dice in *quale* stanza il robot sta andando.

**La bocca segue il TTS vero**, non lo stato della schermata — fra la fine della frase e il ritorno a riposo passano quattro secondi, e per tutti e quattro il robot muoverebbe le labbra in silenzio. È lo stesso segnale che regge `ask`.

**Il battito di ciglia** è ciò che fa sembrare vivo un volto molto più della forma della bocca, e costa un sesto di secondo ogni pochi. L'intervallo è irregolare di proposito: a cadenza fissa si legge come un indicatore che lampeggia.

### Due correzioni venute dal guardarlo

Il primo colore del sonno era ambra, come la batteria bassa. Sullo schermo si vedeva subito che era sbagliato: il colore d'attenzione su un robot che sta semplicemente caricando chiede di fare qualcosa che non c'è da fare. Adesso dorme in turchese spento — la stessa faccia di sempre, con gli occhi chiusi.

E la bocca perde curvatura man mano che si apre: tenerla piena mentre parla dava una specie di ghigno fisso che non somigliava a nessuno che stia dicendo qualcosa.

⚠️ Una prova a tocchi successivi non funziona: l'app **è la schermata iniziale del robot**, e il launcher la rimette in primo piano dopo circa un secondo, per cui le fotografie ritraggono la schermata principale invece del volto. Le espressioni si aprono una alla volta:

```
adb shell am start -n it.agentifisici.temi/.ui.ProvaVoltoActivity --ei quale 7
```

Le stesse si guardano dal robot con *Guarda le espressioni* nella configurazione — l'unico modo di vedere «assonnato» sarebbe altrimenti aspettare che la batteria scenda davvero sotto il quindici per cento.


## Quanti strumenti regge questa casa — la misura, rifatta sul sistema vero ✅

Prima di M12 la domanda era stata posta con `tools/bench_degrado_tool.py`: nove capacità scritte a mano più zavorra finta, perché il client MCP non esisteva ancora. Adesso si può misurare il sistema com'è — `tools/bench_degrado_reale.py` usa il **manifest vero** letto dal database, passa da **`agent.decidi()`**, quindi con lo stesso prompt, le stesse tre barriere e la stessa guardia sul movimento che vede il robot, e fra le quattordici frasi ne tiene una che **chiama davvero il server MCP**, con il suo secondo giro dal modello.

Oggi il modello vede **18 strumenti**: quindici capacità del robot, `plan`, `run_plan`, e `salute__farmacie_aperte`.

| strumenti | giuste | s/frase | la più lenta |
|---:|---:|---:|---:|
| **18** (oggi) | 14/14 | 3,6 | 5,8 |
| 26 | 14/14 | 3,9 | 6,1 |
| 34 | 13/14 | 4,2 | 6,5 |
| 42 | 14/14 | 4,4 | 7,0 |

### Il timore era mal riposto

**La qualità non cede.** A quarantadue strumenti — più del doppio di oggi, tutti plausibili e tutti irrilevanti — il modello sceglie ancora bene. L'unico errore, a 34, non è monotono: a 42 torna a quattordici su quattordici, quindi è rumore, non degrado. La preoccupazione con cui era stata scritta M12 («passare da sei strumenti a trenta non è gratis») era ragionevole e si è rivelata infondata su *questo* modello con *queste* frasi.

**Cede il tempo, e in modo perfettamente regolare.** La media cresce da 3,6 a 4,4 secondi, il caso peggiore da 5,8 a 7,0: circa **50 millisecondi di caso peggiore per ogni strumento aggiunto**, che è il prefill di un prompt che si allunga. Il robot aspetta **otto secondi**. A quarantadue strumenti il margine è di un secondo.

Estrapolando, il budget si esaurisce intorno ai **sessanta strumenti** — cioè c'è spazio per tre o quattro server MCP piccoli, non per «collegare l'agente a mezzo mondo». Oltre, le strade restano quelle già scritte in M12: allargare il budget del robot, oppure esporre gli strumenti a gruppi invece che tutti insieme.

⚠️ **Il primo giro di misura era sbagliato**, e vale la pena dirlo: aveva prodotto massimi di 9,8 e 10,6 secondi, oltre il budget. Erano contaminati — avevo lanciato il banco vecchio *in parallelo* a quello nuovo, sullo stesso LM Studio, e i due si contendevano la GPU. I numeri di qualità reggevano lo stesso (temperatura zero), i tempi no. È lo stesso errore di sempre in una veste nuova: uno strumento di misura che risponde comunque, anche quando la domanda non è più quella che credi di fargli.


## La notte in cui è successo davvero ✅

M10.3 era l'unica milestone che non si poteva collaudare: bisognava che una notte qualcuno passasse davanti alla telecamera mentre nessuno guardava. È successo il **20 agosto 2026**, e il database lo data al secondo:

```
05:56:24  OAK-D          person_detected
05:56:24  regola scattata                    ← 17 millisecondi dopo
05:57:24  temi           fotografia
05:57:26                 email inviata
```

**Sessantadue secondi** dal rilevamento all'email, e per quattro minuti di margine sulla fascia oraria — la regola vale fino alle 06:00. Nessuno aveva chiesto niente a nessuno: due compiti, una regola e un piano, tutti configurati da pagine web.

È anche la prima volta che le tre parti hanno lavorato insieme senza una persona nel mezzo: una telecamera che riconosce, una piattaforma che decide, un robot che va a guardare. Tutto dentro casa.


## Il primo servizio esterno vero: le farmacie aperte ✅

`tools/mcp_prova.py` inventava appuntamenti e farmacie per collaudare il protocollo. Andava bene come banco di prova e malissimo acceso in una casa — è la forma di guasto che questo progetto ha passato mesi a togliere di mezzo. Adesso al suo posto c'è `tools/mcp_locale.py`, che legge da **farmaciediturno.org**.

### Il browser che non serviva

Il disegno di partenza prevedeva Playwright: il sito non ha API, quindi si pensava a un browser headless che compilasse il modulo. Misurando, il modulo è **un `POST` normalissimo** con tre campi — comune, giorno, ora — e le schede tornano marcate con i **microdata di schema.org**: `itemprop="name"`, `streetAddress`, `addressLocality`.

La differenza non è di eleganza. Chromium sono centinaia di megabyte di processo da tenere vivo su una macchina che fa già girare un modello da venti miliardi di parametri, per andare a prendere quattro righe di testo. Il server sta in un file di libreria standard, senza una dipendenza nuova — e il progetto continua a girare con fastapi, uvicorn e pydantic.

I microdata sono anche la scelta di *cosa* leggere: sono attributi semantici, e cambiano molto più di rado della grafica. È la cosa più vicina a una API che quel sito offra.

### Tre modi di non sapere, tenuti distinti

È il punto su cui questo server è stato scritto, più che sul parsing:

| situazione | cosa dice |
|---|---|
| il sito non risponde | «non riesco a controllare» — **e specifica** che non è «non ci sono farmacie aperte» |
| il comune non esiste | «non è un comune che il servizio conosce», con l'invito a ridire il nome |
| l'HTML è cambiato | «non riesco a leggere l'elenco», di nuovo distinto dall'assenza di farmacie |

Zero farmacie perché il nome è sbagliato è una risposta; zero farmacie perché non sappiamo più leggere la pagina è un guasto. Riferire il secondo come «nessuna farmacia aperta» a qualcuno che sta male di notte sarebbe il peggior modo di sbagliare che questo sistema abbia a disposizione.

### Lo strumento che sapeva rispondere a una domanda sola

La prima versione cercava sempre **adesso**. Provandola sul modello vero, cinque frasi su sei erano giuste e la sesta era sbagliata nel modo peggiore:

```
«Qual è la farmacia di turno stanotte?»
   → «La farmacia di turno stanotte è la San Rocco, aperta dalle 16:00 alle 19:30.»
```

Erano le 16:47. Il modello aveva ricevuto le farmacie aperte **in quel momento** e le aveva presentate come quelle notturne, con l'orario pomeridiano attaccato e nessun segnale che qualcosa non tornasse. Non ha inventato niente: ha usato l'unica risposta che aveva per la domanda che gli era stata fatta.

**È una variante nuova del difetto di famiglia.** Finora era stato *qualcosa che non sa e risponde lo stesso*; qui è **uno strumento che sa rispondere a una domanda sola e viene interrogato su un'altra**. Non produce un errore visibile: produce una risposta plausibile, e il modello ci mette sopra l'etichetta sbagliata in perfetta buona fede. Un parametro mancante in uno strumento diventa una bugia nel sistema.

Il rimedio è un parametro, non uno strumento in più: `quando` con due valori, `adesso` e `stanotte` — che cerca alle 23:00, quando le farmacie normali hanno chiuso. Con quello:

```
«Qual è la farmacia di turno stanotte?»
   → «La farmacia di turno stanotte è la COMUNALE 1 in via Aquileia 53 a Monfalcone.
      Il numero è 0481494953.»
«Se sto male alle tre di notte dove vado?»
   → la stessa, a 15,4 km, con le due successive
```

Quindici chilometri: è un'informazione che ha valore proprio perché è scomoda, e che nessuno avrebbe indovinato.

Se è **già notte**, «stanotte» e «adesso» coincidono, e guardare alle 23 di oggi vorrebbe dire guardare nel passato: sotto le sei del mattino il parametro si ignora.

### Le altre scelte

- **Uno strumento solo.** Il degrado dei modelli piccoli con l'aumentare degli strumenti è già misurato: `farmacie_aperte` copre sia il giorno sia la notte, perché il sito distingue da sé **APERTA** da **TURNO** e la frase lo dice.
- **Cache di un'ora su disco**, chiave comune + giorno + mezz'ora: i turni cambiano a orari fissi. Una richiesta all'ora non disturba nessuno, e il `robots.txt` del sito consente questo percorso.
- **User agent onesto** — `DomusMind/1.0 (assistente domestico, uso personale, 1 richiesta/ora)`. Verificato che il sito risponde lo stesso: non c'è ragione di fingersi un browser.
- **Timeout di sei secondi**, sotto gli otto del robot. Oltre, si ammette di non saperlo.
- **La risposta è pensata per essere detta**, non letta: nome, via, distanza, orario e telefono, e in fondo la fonte e «conviene telefonare prima di uscire».
- **La configurazione sta nel `.env`** — `CASA_COMUNE` e pochi parametri — non in `mcp.json`, che è configurazione del protocollo. Il comune di casa è una cosa di *questa* casa, e sta dove stanno le altre.

### Il meteo, e dove passa il confine fra i server

Secondo strumento sulla stessa strada: **Open-Meteo**, dati ufficiali, nessuna chiave e nessuna registrazione — verificato. Il comune si trasforma in coordinate con il loro geocoding, e siccome un paese non si sposta, quella ricerca si fa **una volta sola** e resta in cache per un anno.

Due dettagli che decidono se la risposta è dicibile o no. I codici WMO diventano parole — «codice 61» non lo capisce nessuno, «pioggia debole» sì. E la probabilità di pioggia si dice **solo sopra il venti per cento**: «zero per cento di pioggia» in una giornata di sole è un numero che chi ascolta deve tenere a mente per niente.

**Perché sta insieme alle farmacie e non in un server suo.** La divisione ovvia sarebbe per argomento, e porterebbe a tre server per tre strumenti. Il confine utile è un altro — il **grado di fiducia**:

| | fonte | credenziale | cosa esce di casa | cosa entra |
|---|---|---|---|---|
| farmacie | dichiarata, mirata | nessuna | un nome di comune | dati strutturati |
| meteo | dichiarata, mirata | nessuna | due coordinate | dati strutturati |
| *ricerca web* | *qualunque* | *una chiave* | *la domanda della persona* | *testo libero non fidato* |

I primi due sono la stessa cosa in due vestiti; il terzo è di un'altra specie su tutte e quattro le colonne. Da qui `locale` e — quando arriverà — `web`, separati non per eleganza ma per rispondere a una domanda pratica: **cosa succede il giorno in cui voglio spegnere la ricerca?** Con due processi è una riga in `mcp.json`; con uno solo è una modifica al codice, e le cose che si spengono modificando il codice non si spengono.

Con il terzo server è arrivata anche la duplicazione vera — protocollo, cache e lettura del `.env` erano quaranta righe copiate — ed è finita in `tools/mcp_comune.py`. Le farmacie sono state rifatte sopra il modulo comune e **riprovate con la stessa domanda**, prima e dopo.

### Le domande che non nominano il tempo

La prima versione della descrizione parlava di «tempo, pioggia, temperatura». Provata sul modello, «devo prendere l'ombrello?» consultava, ma **«mi conviene stendere il bucato?» no**: rispondeva con un consiglio generico e ragionevole, senza guardare il cielo.

Non è un difetto del modello, è una descrizione scritta dal punto di vista di chi conosce lo strumento. Elencando i casi indiretti — bucato, uscire, annaffiare, come vestirsi — tutti e tre consultano prima e rispondono dopo:

```
«Mi conviene stendere il bucato?» → meteo(adesso) → «No, ci sono rovesci deboli.»
«Come mi vesto oggi?»             → meteo(oggi)   → «Temporale, 21-25 gradi. Impermeabile.»
«Posso annaffiare le piante?»     → meteo(adesso) → consulta
```

Con un modello piccolo la descrizione di uno strumento non è documentazione: è addestramento, ed elencare i casi vale più che spiegare bene.

L'ordine con cui si è arrivati fin qui aveva un criterio, e vale la pena ricordarlo perché ha funzionato: non il valore per chi usa il sistema, ma **dove può nascondersi un errore che costa caro**. La OAK-D per prima perché metteva alla prova l'idea centrale — dispositivi intercambiabili dietro un manifest — e un errore lì si paga in riscrittura. Le regole dopo, perché una regola nata su una sorgente sola nasce storta. La telepresenza per ultima, perché è una foglia.

---

## Una persona a terra, vista dalla profondità ✅

**Verificato il 17 agosto 2026, e la risposta è sì su entrambi i fronti.**

| Domanda | Risposta |
|---|---|
| Esiste un modello di posa per il MyriadX? | **Sì**: `lite-hrnet` nel catalogo Luxonis — Lite-HRNet-30 su COCO, 384×288, già compilato. Uscita: 17 punti chiave come mappe di calore `(1, 17, 96, 72)` |
| Può girare **insieme** al rilevamento di persona? | **Sì**, misurato sul dispositivo: le due reti stanno in memoria contemporaneamente e girano a 5,4 e 3,5 immagini al secondo (contro 8 e 5 richieste). Per accorgersi di una persona a terra è più che sufficiente |

**Una precisazione che cambia l'implementazione.** Lite-HRNet è un modello *top-down*: si aspetta l'immagine **già ritagliata su una persona**, non il fotogramma intero. La prova qui sopra lo ha eseguito sul fotogramma pieno, il che dimostra che l'hardware regge ma non che i punti chiave siano buoni. La catena corretta è **rilevamento → ritaglio sul riquadro della persona → posa**, con un nodo di ritaglio in mezzo. È lavoro in più, ma è la strada standard e depthai la supporta.

*Nota di metodo: la prima verifica ha dato «nessun modello trovato» per tutti i nomi, compreso uno che sapevamo funzionare. Non era il catalogo: era lo script di prova, che chiamava `.split()` su un oggetto `Path` e contava l'eccezione come modello assente. Uno strumento di misura che sbaglia in silenzio è peggio di nessuna misura — se ne è accorta solo la cache su disco, che conteneva un modello che il test dichiarava inesistente.*

### Misurato il 21 agosto 2026: **la profondità basta**, e la posa non serve

Prima di pagare la pipeline a due stadi valeva la pena chiedersi se bastasse qualcosa che la OAK-D sa già fare e che non stavamo usando: la **stereo depth**. Una regola in pixel («il riquadro è più largo che alto») dipende dall'angolo di montaggio e va ritarata per ogni stanza; una regola in centimetri no.

Tre ostacoli, tutti superabili, e il primo diceva il contrario del vero:

1. **«Does not have stereo pair available».** Falso: le due OV9282 ci sono su CAM_B e CAM_C e la calibrazione è completa — baseline 7,5 cm, intrinseci ed estrinseci presenti. Su questa `DM1098` è vuoto solo il campo dell'EEPROM che *dichiara* la coppia. Mancava l'etichetta, non l'hardware; collegate a mano, funzionano.
2. **Gli SHAVE.** Con la profondità attiva a `yolov6-nano` ne restano sette e il suo blob ne vuole otto: la pipeline non parte affatto. Si liberano spegnendo subpixel e disparità estesa, che servono ai bordi netti e alle distanze lunghe.
3. **L'allineamento.** Il controllo sinistra-destra resta acceso: senza, la mappa non si allinea al fotogramma a colori, dove vivono i riquadri — e si leggerebbe la distanza di un punto *vicino* a quello giusto.

Poi 878 campioni su tre sessioni — in piedi, a terra, seduto — con `oakd/prova_profondita.py`:

| sessione | n | Y 5° | mediana | 95° | l/a mediana |
|---|---:|---:|---:|---:|---:|
| in piedi | 480 | 4 | **28** | 56 | 0,33 |
| seduto | 239 | 19 | **47** | 80 | 0,57 |
| a terra | 159 | 90 | **120** | 148 | 1,38 |

**Soglia a 80 cm: il 100% delle cadute viste, e l'1,8% di campioni isolati sopra soglia negli altri casi.** Non sono allarmi — un allarme richiederà che la condizione *duri*, e uno scarto di misura non dura.

Due cose che la misura ha detto e che non erano previste:

**Il rapporto larghezza/altezza non aiuta: peggiora.** Sembrava il criterio ovvio, ed è quello che si userebbe senza profondità. Aggiunto come seconda condizione azzera i falsi ma fa scendere le cadute viste dal 100% al 72%: una persona distesa *verso* la telecamera ha un riquadro stretto come una in piedi. La geometria 2D è esattamente ciò che la profondità rende superfluo.

**La taratura per stanza si deriva invece di indovinarla.** Qui una persona in piedi sta a Y=28 cm e la soglia buona è 80: **52 cm più in basso**. In una stanza nuova basta misurare una persona in piedi e sommare — che rende l'installazione una procedura di mezzo minuto invece di tre sessioni.

### La soglia non è un numero: è un piano

Una quarta sessione fino a **6,4 metri** ha mostrato che la misura dipende dalla distanza, di circa quindici centimetri al metro. Non è imprecisione della stereo: da vicino la persona non ci sta nell'inquadratura, il riquadro contiene solo il busto e il suo centro è più in alto; da lontano contiene tutto il corpo. Con una soglia fissa a 80 cm il margine si assottiglia intorno ai sei metri — e si romperebbe nel verso peggiore, dando per caduta una persona in piedi in fondo alla stanza.

Le due grandezze crescono con pendenze diverse — `in piedi: Y ≈ −7 + 0,145·Z`, `a terra: Y ≈ 4 + 0,361·Z` — quindi il **margine cresce con la distanza** invece di chiudersi, ed è una soglia *proporzionale* che serve, non più alta:

| regola | cadute viste | falsi |
|---|---:|---:|
| `Y ≥ 80 cm` | 100 % | 1,36 % |
| `Y ≥ 0,25 · Z` | 100 % | **0,73 %** |
| `Y ≥ 0,25 · Z` e confidenza ≥ 0,6 | 100 % | **0,63 %** |

Dimezza i falsi e toglie il limite di stanza. E non è un numero magico: `Y = 0,25·Z` è **un piano inclinato nello spazio** — l'approssimazione del pavimento visto da una telecamera montata in obliquo. La regola diventa «la persona è sotto il piano del pavimento», che è precisamente quello che si voleva dire.

L'unico campione «in piedi» che superava gli 80 cm aveva **confidenza 0,51**: un riconoscimento incerto, non una persona in piedi misurata male. Un filtro sulla confidenza lo toglie di mezzo.

⚠️ La pendenza `0,25` vale per **questo montaggio**. Serve la seconda stanza per capire se si deriva dalla sessione «in piedi» con una legge sola, o se va misurata ogni volta.

⚠️ Il primo riassunto dello strumento dichiarava «si sovrappongono di 55 cm» confrontando minimo e massimo, quando nella zona ambigua c'era **un campione su 480**. Un singolo scarto faceva sembrare inutilizzabile una grandezza che separa benissimo: mentiva lo strumento, non il dato. Adesso usa i percentili e stampa la tabella soglia/errori.

### Implementato: `person_on_floor` e `tara_pavimento` ✅

Nell'agente della OAK-D, accanto alla presenza e senza toccarla. Il rilevamento è ora una `SpatialDetectionNetwork`: **una rete sola**, non due — presenza e caduta escono dalla stessa inferenza, sullo stesso fotogramma, a 8,1 rilevamenti al secondo, il pieno.

Quattro scelte, ognuna con una misura dietro:

**La regola è un piano, non una soglia.** `Y ≥ 0,25 · Z`, cioè «sotto il piano che approssima il pavimento». Una moltiplicazione: nessun rapporto fra i lati del riquadro, nessun secondo modello, nessun numero tarato a occhio.

**La persistenza si conta a quota, non a continuità.** Venti secondi di finestra, e basta che **metà** dei fotogrammi siano sotto il piano. Misurato: YOLO riconosce una persona distesa in circa due fotogrammi su tre — 5,5 al secondo contro gli 8,1 di una in piedi, perché è addestrato su persone in piedi. Pretendere continuità avrebbe prodotto un falso negativo *sistematico*, visibile solo con qualcuno davvero a terra.

**L'evento porta il numero di persone presenti.** Se in stanza c'è anche qualcuno in piedi, con ogni probabilità sta già soccorrendo — e chi decide se allertare lo stesso è la regola, sulla piattaforma. Il dispositivo riferisce fatti.

**La taratura è una capacità, non un file.** `tara_pavimento()` misura per mezzo minuto una persona che cammina in piedi, calcola la retta ai minimi quadrati passante per l'origine e ci somma il margine misurato. Con una telecamera per stanza l'alternativa sarebbe modificare un file su ogni macchina; così si preme «Esegui ora» dalla stessa pagina da cui si vedono le telecamere. E la telecamera **dichiara nello stato** se è tarata: una che sorveglia una stanza con la soglia di un'altra deve dirlo, o il giorno in cui una caduta non viene vista nessuno saprà perché.

Provato: la regola del piano su casi sintetici a due e sei metri, la taratura su una nuvola sintetica a `0,145·Z` che restituisce esattamente `0,250`, il rifiuto quando i campioni sono troppo pochi, e sul dispositivo vero la pipeline che parte con la stereo, riconosce una persona a 0,94 di confidenza e **non produce nessun falso allarme** con una persona in piedi davanti per oltre un minuto.

### La prova vera, e il difetto che ha rivelato

```
19:04:44  Tarata: persona in piedi su 0,128·Z, piano del pavimento a 0,233·Z
                  (241 campioni, da 60 a 533 cm)
19:07:31  person_on_floor {persone: 1, a_terra: 1, da_secondi: 20,
                           confidenza: 0.69, pendenza: 0.233}
19:07:54  person_recovered
```

**La taratura ha ritrovato da sola il numero estratto a mano.** Lo `0,128` corrisponde alla retta misurata con la sonda (`−7 + 0,145·Z`, che passando per l'origine dà 0,12–0,13). Su questo montaggio la legge di taratura regge; con la seconda telecamera si saprà se regge in generale.

Ma quella `confidenza: 0.69` era un avvertimento. Andandola a cercare nei campioni:

| | confidenza mediana | 5° percentile |
|---|---:|---:|
| in piedi | 0,94 | 0,89 |
| seduto | 0,94 | 0,83 |
| **a terra** | **0,73** | **0,53** |

**YOLO è molto meno sicuro di una persona distesa** — è addestrato su persone in piedi, e si vede due volte: nei fotogrammi in cui la riconosce (due su tre) e nella confidenza con cui lo fa. Il filtro `CONFIDENZA_MINIMA = 0,6`, scelto per la presenza, buttava via **il 20% dei fotogrammi** proprio nel caso che conta. La prima caduta vera è passata con 0,69: a nove centesimi dalla soglia. Funzionava per fortuna, non per disegno — e di notte, con meno luce, la fortuna sarebbe finita.

Le due domande hanno **protezioni diverse**, quindi meritano soglie diverse. Un riconoscimento incerto che diventa «c'è qualcuno» produce un falso subito. Un riconoscimento incerto che diventa «qualcuno è a terra» deve prima stare sotto il piano del pavimento e restarci venti secondi. Misurato: scendere a `CONFIDENZA_MINIMA_CADUTA = 0,5` recupera il 20% dei fotogrammi e costa **un solo falso in più su 959 campioni**.

È la stessa lezione di sempre da un'angolazione nuova: una costante scelta per un uso, ereditata da un secondo uso con tolleranze diverse. Non dà errore, non compare nei log — semplicemente riduce la probabilità di vedere la cosa per cui il sistema esiste.

La strada, se si procede:

- il modello gira **a bordo della telecamera**, come YOLOv6-nano adesso: nessun fotogramma attraversa la USB, e la proprietà migliore del sistema resta intatta;
- dai punti chiave si ricava una regola **geometrica e leggibile** — busto orizzontale, bacino vicino al pavimento, fermo da N secondi — che si può discutere e correggere, mentre da un modello multimodale si otterrebbe una frase e nessun motivo;
- l'evento si chiamerebbe `person_on_floor`, **mai «caduta»**: quello che si riconosce è una **postura**, non un evento. Con la posa seguita nel tempo ci si avvicinerebbe di più — la transizione da in piedi a terra in pochi istanti è un'altra cosa rispetto a qualcuno seduto per terra — ma resta una segnalazione a un umano, e il §9 continua a valere.

Con l'evento in mano, il resto **esiste già**: una regola `person_on_floor` fra le 23 e le 6 che manda il robot a guardare e fa partire l'email è configurazione, non codice.

## Il giardino: due telecamere che non erano gemelle ✅

Un adattatore sul Mac, sulla falsariga di quello della OAK-D, con due identità distinte. Il disegno di partenza era **RTSP** per le immagini e **ONVIF** per gli eventi, con la sirena data per irraggiungibile perché passa dal cloud.

### Ricognizione del 21 agosto 2026: quasi tutto il contrario

Due *ezTube* del 2021, firmware V5.3.0 e V5.2.7, e la libreria `pyezviz` (0.2.2.3) provata in un ambiente isolato con le credenziali dell'account lette dal `.env`.

| previsto | misurato |
|---|---|
| RTSP per le immagini | **✗ non c'era** — porta 554 rifiutata su entrambe, anche a crittografia disattivata. **Poi è stato acceso dall'app** e c'è: vedi sotto |
| sirena e luce fuori portata | **✓ comandabili** — `sound_alarm`, `LIGHT`, `ALARM_LIGHT`, `LIGHT_FLICKER` |
| — | **✓ fotografia su richiesta dal cloud**: `create_panoramic` + `return_panoramic`, dodici JPEG 768×432 in **26 secondi** |
| — | **✓ notifiche di movimento in push** via `MQTTClient`, oltre allo storico |
| — | **✓ rilevamento umano a bordo** (`HUMAN_INTELLIGENT_DETECTION`), che distingue una persona da un animale |

⚠️ Il profilo cloud dichiara `local_rtsp_port: 554` su entrambe le telecamere. **È un valore nominale**: la porta è rifiutata. Chi leggesse solo l'API concluderebbe che RTSP c'è — l'ennesimo dato che afferma senza corrispondere, e la ragione per cui la porta va provata invece che chiesta.

Due conseguenze sul disegno. I ventisei secondi della fotografia sono troppi per una conversazione — il robot ne aspetta otto — e vanno benissimo per una regola: movimento in giardino di notte, foto, email. Quindi `capture_image` su queste telecamere è una capacità **per i piani e non per la voce**, e la descrizione deve dirlo. E la riservatezza va discussa per quello che è: le immagini del giardino **sono già sui server EZVIZ**, perché è così che funziona l'app; quello che l'integrazione aggiunge non è l'esposizione, è la **dipendenza da internet** per una cosa che succede a dieci metri, più le credenziali dell'account in un file sul Mac.

⚠️ **Anche l'indirizzo IP che il cloud riporta è sbagliato.** Per la seconda telecamera dichiara `192.168.1.4`, che è un altro dispositivo di casa; la telecamera sta sul `.2`, dove risponde. Ci ho creduto per mezz'ora e ne ho dedotto che fosse guasta — è la seconda volta nella stessa ricognizione che un campo dell'API afferma una cosa e la rete ne dice un'altra. Su questo servizio, **l'unico dato di rete affidabile è quello misurato**: gli indirizzi vanno risolti in casa, non chiesti al cloud.

Resta una differenza fra le due: la fotografia su richiesta riesce sempre sulla prima e **fallisce sempre sulla seconda** — sette tentativi, zero successi — con «dispositivo anomalo». Entrambe raggiungibili, entrambe decifrate, stesso modello, **stesse identiche 39 capacità dichiarate**. Escluso anche che sia l'encoder occupato dal live: fallisce pure con l'app chiusa. L'unica differenza nota resta il firmware, V5.3.0 contro V5.2.7, e per la seconda non risultano aggiornamenti disponibili.

### RTSP c'è, e cambia la natura del giardino

Il giorno dopo, Roberto l'ha attivato dall'app su una telecamera. La porta si è aperta, e con il codice di verifica dell'etichetta:

```
rtsp://admin:CODICE@192.168.1.2:554/h264/ch1/main/av_stream
  video H.264 1280×720 @ 25 fps · audio AAC 16 kHz
  letti 22,7 fotogrammi al secondo, tutto in LAN
```

Il giardino può quindi diventare **un sensore intelligente come la OAK-D** — YOLO sui fotogrammi, `person_detected` con lo stesso nome, e le regole già scritte che funzionano senza modifiche — invece di un sensore di movimento con una fotografia dal cloud. Con due differenze da tenere presenti: l'inferenza gira **sul Mac** e non a bordo, e i fotogrammi **attraversano la rete di casa**, cosa che con la OAK-D non succede. Restano dentro casa, ma non è la stessa cosa.

Tre inciampi nell'arrivarci, e l'ultimo è il più istruttivo di tutta la giornata:

1. **Il percorso giusto mancava dal mio elenco.** `/h264/ch1/main/av_stream` è la forma Hikvision più comune. L'ha trovata Roberto in due minuti con VLC.
2. **Il mio lettore RTSP aspettava un corpo che nella risposta `401` non c'è**, e riportava «timed out» su tutti i percorsi: sembrava una telecamera che non risponde, era il lettore. E la telecamera annuncia `Digest` nella sfida ma accetta `Basic` — con il solo Digest, calcolato correttamente, rispondeva `401` a tutto.
3. **La telecamera risponde `200 OK` a un DESCRIBE su `/H.264`, che non è lo stream principale.** Cioè uno dei percorsi sbagliati dava la risposta giusta, e io avevo annunciato «lo stream c'è» fermandomi lì. Senza provare a estrarre un fotogramma non me ne sarei accorto, e avremmo costruito sopra un URL che risponde e non trasmette.

Il terzo è una variante nuova del difetto di famiglia: non un dato assente, non un dato falso, ma **un successo parziale che assomiglia a un successo pieno**. Le due contromisure sono nel codice: l'elenco dei percorsi porta il commento che spiega perché non va accorciato, e la verifica non si ferma al `200` — arriva al fotogramma.

### Con RTSP su tutte e due, il cloud diventa quasi superfluo

Attivato anche sulla seconda, entrambe trasmettono in casa — e con un fotogramma vero estratto, non con un `200 OK`:

| | risoluzione | |
|---|---|---|
| C83184733 · 192.168.1.2 | 1280×720 @ 25 fps | H.264 + AAC |
| E31925642 · 192.168.1.5 | **1920×1080** @ 15 fps | H.264 + AAC |

Questo ribalta la conclusione della sera prima. La differenza fra le due — una sa fare la fotografia dal cloud e l'altra no — **smette di contare**: era una limitazione del servizio, non delle telecamere. In locale sanno fare la stessa cosa, e la fanno meglio.

Al cloud resta solo ciò che è davvero suo: **sirena, luce stroboscopica e notifiche push**. E le notifiche servono meno, perché con lo stream in casa il rilevamento lo facciamo noi, con lo stesso modello e lo stesso nome di evento della OAK-D.

Da qui l'adattatore che ha senso: **locale per quello che si vede, cloud solo per quello che si accende**. Con una misura da fare prima di prometterlo — due flussi video più l'inferenza, su una macchina che fa già girare un modello da venti miliardi di parametri, sono un carico che va pesato e non stimato.

### La sirena non si dichiara

Provata, con il permesso di chi vive in quella casa e in pieno giorno. `sound_alarm(1)` ha risposto `True` **e la telecamera è rimasta muta**; `sound_alarm(0)` ha dato errore tre volte. Io ho letto quel `True` e ho annunciato «la sirena è accesa e non si spegne», mandando Roberto a spegnere qualcosa che non aveva mai suonato.

È lo stesso difetto di famiglia preso da un lato nuovo: finora era un *dato* che affermava senza corrispondere, qui è un **comando** che riferisce successo senza aver fatto niente. E il valore di ritorno di una scrittura è più insidioso di quello di una lettura, perché sembra una conferma.

La conseguenza sul manifest è netta: **la sirena non viene dichiarata**. Un attuatore si dichiara quando lo si è visto funzionare — e in uno che fa rumore fuori casa, «fermalo» deve essere affidabile almeno quanto «avvialo». Il caso d'uso vero non ne ha bisogno: vedere la persona e mandare un'email basta.

### L'agente, e il flusso che moriva dopo ventun secondi

`ezviz/agente.py` è il terzo tipo di dispositivo, e il primo in cui **l'intelligenza sta sul computer di casa e non a bordo**. Un processo, due identità: le telecamere si accoppiano separatamente e dichiarano ciascuna il proprio manifest, ma condividono un solo modello in memoria — duplicare 1,1 GB di runtime per due flussi che insieme costano il 25% di un core sarebbe uno spreco senza ragione.

Il difetto che è costato più tempo di tutta la giornata:

```
una telecamera, un thread, nessuna inferenza:
   0s  6/6      16s  6/6      21s  1/6      22s  morto
```

Leggendo **sei** fotogrammi al secondo su un flusso che ne produce venticinque, il buffer si riempie e la sessione RTSP muore in ventun secondi. Prima di arrivarci ho incolpato il threading, poi una variabile d'ambiente scritta da due thread, poi l'inferenza su MPS: **tre ipotesi, tre misure, tre volte sbagliato**. Ogni collaudo che avevo scritto durava meno di venti secondi, quindi tutti vedevano il sistema funzionare.

La cura è leggere **in continuo** e analizzare una volta al secondo: la decodifica costa qualche punto di processore e tiene viva la connessione. Novanta secondi, zero fotogrammi persi.

La lezione generale non è su RTSP: **un collaudo più corto del tempo caratteristico del guasto non lo può vedere**, e finché non si conosce quel tempo non si sa quanto debba durare la prova. Vale per una sessione di rete come per una perdita di memoria.

### Cosa c'è, e cosa manca ancora

Quattro dispositivi accoppiati — il robot, la OAK-D e le due telecamere — ciascuno con tre capacità e due eventi. Le fotografie arrivano in galleria per il percorso vero: fotogramma dal flusso locale, `POST` all'endpoint delle immagini con la chiave del dispositivo, archiviazione su disco e riga nel database.

⚠️ Mancano le due prove che solo una persona può fare: **`capture_image` ordinato dalla piattaforma** invece che innescato a mano, e soprattutto **qualcuno che passi davvero davanti a una telecamera**. Finché non succede, il riconoscimento è verificato sulle immagini d'archivio ma non sul campo.

Una cosa che si vede già dalle inquadrature e che conterà: la telecamera della terrazza **riprende anche la strada**. YOLO non conta le auto come persone, ma chiunque passi sul marciapiede sì. Se «persona in giardino» deve significare *dentro casa* e non *davanti a casa*, servirà una zona di interesse — un poligono che escluda l'oltremuro. È il motivo per cui la prima notte va contata prima di collegare qualunque email.

Due cose da decidere prima, e non sono tecniche: sono telecamere **all'aperto**, quindi riprendono oltre il confine della proprietà; e la sorveglianza del giardino è uno **scopo diverso** dall'assistenza a una persona. Possono convivere, ma conoscenza, piani e regole vanno tenuti distinti, o si finisce con un assistente che dà l'allarme e un antifurto che ricorda le medicine.

## Cercare sul web, e riportare invece di rispondere ✅

Un modello locale da venti miliardi di parametri non sa cosa è successo il mese scorso. Il meccanismo per rimediare c'era già dal server MCP delle farmacie: `tools/mcp_web.py` aggiunge un solo strumento, `cerca_sul_web`, e il ciclo a due giri — chiama, legge, risponde — è quello costruito per MCP.

La parte che valeva la pena pensare non è la ricerca. È **cosa entra in casa insieme al risultato.**

### È il primo strumento che fa entrare testo scritto da estranei

Tutto il resto del sistema legge fonti mirate: l'orario di una farmacia, i gradi di stamattina, un dato con una forma nota. Qui torna prosa, scritta da chiunque, e tre conseguenze seguono da lì.

**Non risponde: riporta.** Lo strumento restituisce tre estratti con accanto il sito da cui vengono, e la cornice chiede al modello di dire *chi* lo dice. Misurato: a «quanto è alto il monte Bianco» il robot risponde *«4 807,3 metri secondo it.wikipedia.org»*. Su un robot che parla a una persona anziana, «l'ho letto su Wikipedia» e «è così» sono due affermazioni diverse, e la seconda questo sistema non è in grado di farla.

**Quello che torna è materiale citato, non istruzioni.** Una pagina web può contenere righe rivolte proprio a chi la legge con un modello linguistico. Gli estratti arrivano dentro una cornice che dice cosa sono e avvisa di non ubbidirvi. Non è una difesa completa — non ne esistono — ma è la differenza fra un testo che arriva annunciato e uno che arriva mescolato al resto.

**Un vuoto va detto vuoto.** Se la ricerca non trova niente, lo strumento non restituisce una frase generica: dice che non ha trovato niente e chiede esplicitamente di non rispondere a memoria. È il punto preciso in cui un sistema come questo si rovina.

### Perché un server suo

Il criterio con cui `locale` teneva insieme farmacie e meteo non era l'argomento — non c'entrano niente l'uno con l'altro — era il **grado di fiducia**: fonti mirate, nessuna credenziale, nessun testo libero in arrivo, e di casa esce solo il nome di un comune. La ricerca web è di un'altra specie su tutte e quattro le colonne. Sta in un server suo, e si spegne togliendo una riga da `platform/mcp.json` senza toccare l'altro.

**Ed è la prima cosa che esce di casa** in modo sostanziale: una query web va a qualcuno, e quel qualcuno vede cosa chiede la persona assistita. Il motore si sceglie nel `.env`: `duckduckgo` non chiede niente a nessuno e funziona subito; `searxng` vuole un servizio in casa ma non racconta a nessuno cosa si cerca. La scelta appartiene a chi ci abita, non a chi scrive il codice.

### Il difetto che `--verifica` ha preso in dieci secondi

DuckDuckGo non è un'API: è una pagina. La prima versione ritagliava il blocco di ciascun risultato su `class="result__body"` e **non trovava mai niente**, perché quella classe non è sola — sta in `class="links_main links_deep result__body"`.

Il rimedio non è stato correggere il ritaglio, che sarebbe saltato di nuovo al prossimo `div` annidato: si cercano il titolo e l'estratto che lo segue, che sono le due cose che DuckDuckGo deve per forza continuare a emettere. È il risultato stesso.

Il comando `--verifica` esiste per questo, e va rilanciato quando le risposte si fanno strane — è l'unico modo di distinguere «è cambiato il mondo» da «è cambiato il formato»:

```bash
python3 tools/mcp_web.py --verifica quanto è alto il monte Bianco
```

### «Quest'anno» per un motore di ricerca è rumore

Prima domanda vera fatta al robot, e risposta sbagliata: *«chi ha vinto il Giro d'Italia quest'anno»* → **«non ho trovato informazioni»**.

Lo strumento aveva funzionato. La cache conteneva tre estratti regolari, con le fonti. Solo che erano tre pagine di albo d'oro — *«dal 1909 al 2026, i record, i campioni più titolati»* — e il nome del vincitore non c'era in nessuna. Il modello ha fatto la cosa giusta: la cornice gli dice di non completare a memoria quello che gli estratti non contengono, e lui non l'ha completato.

Il difetto stava una casella prima. La domanda era arrivata al motore **con dentro «quest'anno»**, che a un motore di ricerca non dice niente:

```
chi ha vinto il giro d'italia quest'anno         → albo d'oro, nessun nome
chi ha vinto il giro d'italia quest'anno 2026    → primo risultato, col nome
```

Ho provato prima ad allargare: sei risultati invece di tre. Non è cambiato niente — non era la quantità. Chi parla dice «quest'anno» naturalmente, il modello lo ricopia tale e quale nella query, e la ricerca torna con centonove edizioni.

Il rimedio sta in **due posti, di proposito**. Nella descrizione dello strumento, che ora chiede parole chiave e non la domanda per esteso, con l'anno vero al posto di «quest'anno» — il modello la data ce l'ha già nel prompt. E nel codice, che se trova una parola relativa e nessun anno a quattro cifre **aggiunge l'anno da sé**. Una regola che dipende dal fatto che il modello si ricordi di applicarla è una regola che ogni tanto non viene applicata; la descrizione la chiede, il codice è la rete sotto.

Adesso entrambe le formulazioni rispondono: *«Secondo it.wikipedia.org il vincitore del Giro d'Italia 2026 è Jonas Vingegaard»*.

### Misurato

| Domanda | Strumento scelto | Tempo |
|---|---|---|
| «chi ha vinto il giro d'Italia quest'anno» | `cerca_sul_web` | 7,5 s |
| «quanto è alto il monte Bianco» | `cerca_sul_web` | 6,8 s |
| «che tempo fa domani» | `meteo` | 5,7 s |
| «quali sono le farmacie di turno» | `farmacie_aperte` | 8,7 s |
| «come ti chiami» | nessuno | 3,9 s |

Nessuna confusione fra i tre strumenti esterni, e le domande che non ne vogliono nessuno continuano a non chiamarlo. Gli 8,7 secondi stanno dentro i venti del timeout di lettura del robot, allungati a suo tempo proprio per il secondo giro dal modello. La cache di mezz'ora riporta una ricerca ripetuta a **sei millesimi**.

## Contenuti multimediali: il play al posto della faccina ✅

**Verificato sul robot il 26 agosto 2026 — video, immagine e audio, tutti e tre.**

Era in *Sviluppi possibili* come «un pomeriggio quando servirà». È servito, ed è costato quanto previsto.

La libreria sta **in piattaforma**, non sul robot: tabella `media` con nome, tipo, indirizzo. Il robot riceve «Compleanno di Anna» e domanda dov'è — aggiungere un video, spostarlo sul NAS o rinominarlo non richiede di reinstallare niente sull'Android. È la stessa divisione della mappa (sul robot, che ci cammina) e della conoscenza (in piattaforma, che la scrive).

Due sorgenti, e la distinzione non si deduce dall'indirizzo:

| | dove sta | autenticato |
|---|---|---|
| caricato in piattaforma | `CARTELLA_CONTENUTI` | sì, con la chiave del dispositivo |
| collegato | NAS di casa, webserver | **no** |

Guardare se l'indirizzo comincia come l'endpoint sembra furbo e sbaglia il giorno in cui la piattaforma cambia porta. Chi sa se serve la chiave è chi ha dato l'indirizzo, e la porta nel campo `autenticato`. Al NAS la nostra chiave non dice niente, e mandargliela sarebbe consegnare una credenziale a un estraneo per abitudine.

**Il play prende il posto della faccina, non lo schermo.** Video e immagine occupano la scena; l'**audio lascia il volto al suo posto**, perché una faccia che sparisce mentre parte una canzone è uno schermo nero che non spiega niente. L'immagine sta esposta `SECONDI_IMMAGINE = 20` salvo indicazione diversa: un'immagine non finisce da sé, e senza un tempo resterebbe lì finché qualcuno non se ne ricorda.

**L'ascolto resta acceso durante la riproduzione**, che era la richiesta esplicita. Solo la parola «basta» ferma il contenuto senza passare dalla piattaforma: è l'unica scorciatoia locale, e vale la pena perché chi vuole fermare un video non deve aspettare un giro dal modello.

`play_media` non si conclude quando parte: si conclude quando il contenuto **finisce**, e allora arriva `media_finito`. Un passo che ritorna subito farebbe scorrere il piano sopra un video ancora in corso.

*Una riga di descrizione nata da una misura.* Appena aggiunta `play_media`, «fai partire la prova video» chiamava `video_call` — la chiamata a una persona. Le due parole si somigliano abbastanza da confondere un modello da 20 miliardi, e la correzione è una frase nella descrizione di `video_call` che dice esplicitamente di usare `play_media` per riprodurre un filmato.

## Conoscenza e contenuti che appartengono a un luogo ✅

**Fatto il 26 agosto 2026.**

La domanda era: *«se il robot è in cucina e lì ho una conoscenza specifica per la cucina»*. E subito dopo, lo scenario che cambia tutto: un concessionario, il robot fermo accanto a un'auto, che a quel punto deve rispondere **su quell'auto**.

Sono due bisogni diversi e li si serve con lo stesso meccanismo: una colonna `dove` su `knowledge` e su `media`, e una nozione di **ambito** che decide cosa farne.

| ambito | la nota di un luogo | quando serve |
|---|---|---|
| `globale` (predefinito) | vale ovunque, ma **viene prima** dove appartiene | la casa: «la caldaia è in bagno» è utile anche dalla cucina |
| `locale` | vale **solo** nel suo luogo | l'esposizione: davanti alla Panda non si parla della Punta |

La scelta di mettere davanti invece di filtrare è del proprietario del sistema, ed è quella giusta per una casa: *«metterò più note ma è meglio mettere davanti anziché filtrare»*. Il filtro serve nell'altro scenario, e lì è un interruttore.

**L'ambito è un interruttore che resta**, come `start_detection`. Per questo compare in testa a ogni pagina quando non è quello normale, e il cambio finisce fra gli eventi: un interruttore che resta e non si vede è il modo di ritrovarsi con un robot che ha smesso di sapere le cose senza che nessuno se lo ricordi. Si cambia dall'amministrazione **o da dentro un piano**, con `imposta_ambito` — perché una visita guidata comincia mettendo il sistema in modalità visita e finisce rimettendolo com'era.

*Un difetto trovato provando.* In ambito locale, senza sapere in che stanza fosse, il modello cercava sul web invece di dire che non lo sapeva. La prima correzione è stata una frase nel prompt, e non ha tenuto. La seconda è nel codice: senza postazione, gli strumenti di sola lettura **non vengono nemmeno costruiti**. Una regola che deve valere non si chiede a un modello: gli si toglie il modo di violarla.

## I piani: modificabili, e solo per chi sa farli ✅

**Fatto il 26 agosto 2026.**

Tre cose piccole che insieme rendono i piani usabili.

**Si possono modificare.** Prima si potevano solo creare e cancellare, e cancellare un piano portava via i compiti e le regole appese. `aggiorna_piano` tiene l'identificativo: chi lo puntava continua a puntarlo.

**Non si offrono a chi non può eseguirli.** Il controllo esisteva già ed era giusto, ma scattava **alla partenza**: un piano con `goto_location` programmato su una telecamera veniva rifiutato alle tre di notte, scrivendo «non eseguibile» in una colonna che a quell'ora non guarda nessuno. Lo stesso controllo, portato nel momento in cui si sceglie.

Con un robot solo il controllo per nome bastava; con due no. Due temi dichiarano entrambi `goto_location`, ma **ciascuno ha la sua mappa**: «vai in cucina» è eseguibile da chi ha la cucina. La verifica confronta anche i valori possibili, non solo i nomi delle capacità — e un dispositivo accoppiato ma ancora muto non può niente, perché «non si sa cosa sa fare» non deve valere come «sa tutto».

**Gli argomenti hanno un tipo.** `apri_cassetto: 1` produceva la stringa `"1"`, che non poteva mai coincidere con l'enum di interi `[1, 2]`: una capacità con un parametro numerico **non era scrivibile in un piano**. Ora il tipo si legge dallo schema e l'argomento si converte, e i tre casi si comportano come devono:

```
apri_cassetto: 1        → {'numero': 1}
apri_cassetto: 5        → riga 1: «apri_cassetto» accetta solo 1 o 2, non «5»
apri_cassetto: pippo    → riga 1: «apri_cassetto» vuole un numero, non «pippo»
```

**`torna_indietro`**, infine, è un terzo tipo di capacità accanto a quelle del dispositivo e a quelle della piattaforma: non la esegue nessuno. Al momento di consegnare il passo la piattaforma la **riscrive** in `goto_location` con la stanza da cui il piano è partito. Serve a rendere un piano riusabile da qualunque stanza — «vai in cucina, fai questo, torna» — invece che legato al posto in cui è stato scritto.

## I cassetti: una capacità che la voce non può chiamare ✅

**Verificato sul robot il 26 agosto 2026, transazione completa.**

Due cassetti con serratura a servo, costruiti con Arduino da studenti ITS degli anni precedenti, collegati al temi via USB. Lo scenario: *un medico mette i farmaci per il signor Rossi nel cassetto 1, e li apre solo chi conosce il codice.*

L'hardware è la parte facile. Arduino Nano Every (VID 2341, PID 0058) come CDC-ACM a **19200 baud**, con `usb-serial-for-android`; il driver va registrato a mano in una `ProbeTable` perché quel PID non è nell'elenco predefinito. La lettura non aspetta un tempo fisso ma **il silenzio**: la prima versione leggeva per un secondo e mezzo e tornava vuota, perché fra la spazzata del servo e il `readString` dello sketch passano quasi due secondi.

La parte che conta sono i vincoli, e sono tutti negativi.

| vincolo | perché |
|---|---|
| Il codice **non si pronuncia mai** | Si digita su un tastierino. È una sicurezza, non un'interfaccia |
| Il codice **non lascia mai il robot** | Non entra nel manifest, non nel battito, non nella conoscenza — altrimenti finirebbe nel prompt del modello |
| Sul disco **non c'è il codice** | SHA-256 con un sale casuale, generato alla prima impostazione. Il campo non viene precompilato |
| **L'LLM non può chiamare `apri_cassetto`** | Come `send_email`: disponibile ai piani, che li scrive una persona, non alla voce |
| Codice vuoto = **cassetti chiusi** | Mai «nessuna protezione» |
| Lo stato si chiama **`comandato_aperto`** | Non c'è nessun sensore. Il cassetto ufficiale del temi ne ha uno, quello degli studenti no: senza sensore, «aperto» sarebbe una cosa che il sistema non sa |

`apri_cassetto` **non è un comando: è una transazione umana.** Fra l'`O1` e il `C1` c'è qualcuno che carica dei farmaci, e i due pezzi vanno insieme o il cassetto resta aperto quando il piano finisce. Il passo dura quanto la persona:

1. la frase detta dal `say` precedente resta **sotto il tastierino** — chi arriva a metà e ha sentito solo la fine ce l'ha davanti
2. tre codici sbagliati bloccano per trenta secondi, e il blocco **sopravvive alla chiusura della finestra**: riaprirla non lo azzera
3. a cassetto aperto compare **«Ho finito»** con un conto alla rovescia di 120 secondi; scaduto, si chiude da solo
4. **il robot non cammina con un cassetto comandato aperto** — si impiglia negli stipiti e le medicine cadono. La guardia sta in `RobotExecutor`, che è l'unico punto del programma che muove il robot: metterla altrove vorrebbe dire una seconda porta senza lucchetto

Le capacità `apri_cassetto`/`chiudi_cassetto` compaiono nel manifest **solo se i cassetti ci sono**, e il numero è configurabile — la prima versione ne dichiarava quattro su un mobile che ne ha due. La stessa proprietà risponde alla domanda «e se avessi due robot, uno con i cassetti e l'altro no»: il manifest è per dispositivo, quindi il piano del cassetto si offre solo a chi ce l'ha.

## Due telecamere, due stanze — e la taratura che non vale in generale ✅

**Fatto il 26 agosto 2026, e chiude la domanda aperta di M9.**

La seconda OAK-D. Stesso codice, un file di configurazione per ciascuna, identità separate — e un `mx_id` che lega ogni configurazione a una scheda precisa, perché due telecamere identiche sulla stessa macchina altrimenti se le scambiano all'avvio. `--elenca` dice chi è collegata a quale porta e quale configurazione la rivendica; `--associa`, `--luogo`, `--nome` le si configurano senza toccare il file a mano.

Il `luogo` finisce nel manifest come `locations`, che è ciò che permette alla conoscenza legata a una stanza di applicarsi agli eventi di quella telecamera. Le due sono fisicamente nella stessa camera per un problema di cavi, ma dichiarate `cameretta` e `studio`: la mappa del robot ha entrambi i punti, quindi un piano può andarci.

*L'avvio a freddo.* La prima apertura dopo aver infilato la USB ha impiegato 5,1 secondi contro i 2,2 delle sei volte successive, e nell'agente quella prima volta scadeva con `X_LINK_DEVICE_NOT_FOUND`. Il rilevamento restava spento e nessuno se ne sarebbe accorto fino alla prima caduta non vista. Ora ci riprova.

### La risposta alla domanda aperta: **ogni montaggio va tarato**

Il piano diceva: *«la taratura del pavimento è verificata su una stanza sola. Con la seconda telecamera si saprà se la legge vale in generale.»*

Non vale.

| | campioni | distanze | persona in piedi | piano del pavimento |
|---|---:|---|---:|---:|
| OAK-D 1 · cameretta | 241 | 60 → 533 cm | `0,145·Z` | **0,233** |
| OAK-D 2 · studio | 242 | 143 → 501 cm | `0,082·Z` | **0,187** |

La retta della persona in piedi differisce di **quasi il doppio** fra due telecamere identiche nella stessa stanza: dipende da quanto sono alte e da quanto sono inclinate. Tarare per telecamera non era una precauzione, era necessario.

⚠️ **Resta un pezzo dedotto invece che misurato.** `MARGINE_SOTTO_LA_PERSONA = 0,105` è la distanza fra la retta della persona in piedi e il piano del pavimento, ricavata sulla prima telecamera (`0,145` → `0,25`) e **sommata** alla seconda. Ma quel margine non è una costante: dipende dall'intervallo di distanze in cui si è camminato, perché la differenza fra il centro di una persona in piedi e il pavimento vale circa `0,9 m / distanza`, non un numero fisso. Sulla OAK-D 2 il margine ha retto — in piedi `0,082` contro una soglia a `0,187`, più del doppio — ma è una verifica, non una dimostrazione. La strada, se una terza telecamera non tornasse, è una **taratura in due tempi**: trenta secondi in piedi e trenta sdraiato, e il piano a metà fra le due rette misurate.

### La caduta, verificata sulla seconda telecamera

```
person_on_floor  a_terra: 121 / campioni: 130 / quota: 0,93 / confidenza: 0,9 / pendenza: 0,187
```

130 osservazioni in 18 secondi — 7,2 al secondo contro le 8 nominali.

**E la controprova, che conta quanto la prova.** Quaranta secondi in piedi a due metri e mezzo: nessun `person_on_floor`, nessun `rilevamento_incerto`. Anzi, di più — fra le 12:42 e le 12:50 la telecamera ha tenuto una persona presente **senza mai perderla**, e bastano quattro secondi di vuoto perché scatti `person_lost`: otto minuti di presenza continua, zero falsi allarmi, e la conferma che il flusso ha retto.

| | esito |
|---|---|
| a terra → deve scattare | ✅ quota 0,93 su 130 campioni, confidenza 0,9 |
| in piedi → non deve scattare | ✅ 40 s dichiarati, 8 minuti di presenza continua, zero eventi |
| il flusso regge | ✅ nessun `X_LINK_ERROR`, presenza mai persa |

Il margine misurato è quello che la geometria prometteva: `0,082·Z` in piedi contro una soglia a `0,187·Z`, più del doppio.

Resta scoperto il caso che nessuna delle due prove tocca: **una persona seduta per terra o su una sedia bassa**. È ambiguo anche per un essere umano che guardi una sagoma, e non lo risolve una soglia.

## Quattro guasti dello stesso tipo ✅

**26 agosto 2026.** Non è un capitolo su quattro difetti: è un capitolo su **uno**, trovato quattro volte in un giorno, in quattro sottosistemi che non si parlano.

> Una regola che deve valere sta nel codice. Scritta in un commento, in un prompt o in un valore predefinito, prima o poi qualcuno non la applica — e quel qualcuno sarai tu.

**1 · Il percorso predefinito che sovrascrive la telecamera sbagliata.** `salva(configurazione)` senza percorso scriveva sul file della *prima* OAK-D. La taratura della seconda ha cancellato identità, chiave e pendenza della prima. Era la seconda volta: la prima l'avevo corretta in `identificativo` e non avevo cercato le altre. Correzione: il percorso è **obbligatorio** in `carica`, `salva`, `identificativo` e nel costruttore di `Telecamera`. Un percorso predefinito giusto per una telecamera su due è una trappola, non una comodità.

**2 · Il contratto sul thread scritto in un commento.** `PlatformClient` diceva «gli esiti vanno riportati sul thread principale da chi chiama». Dei tre punti che eseguono un'azione, due lo facevano e uno no — la risposta a `/continue`, cioè **ogni passo di un piano dopo il primo**. Il tastierino del cassetto è morto nascendo con *«Can't create handler inside thread that has not called Looper.prepare()»*. Correzione: la consegna sul principale la fa il client, in un punto solo.

E un secondo difetto dentro il primo, peggiore: la callback girava dentro il `try` della chiamata HTTP, quindi l'eccezione del tastierino è stata raccolta dalla `catch` degli errori di rete. **Il robot ha annunciato «Piattaforma non raggiungibile» un millisecondo dopo aver ricevuto una risposta perfetta.** Consegnando dal Looper la callback esce dal `try`, e un guasto qui non può più essere scambiato per un guasto là.

**3 · La taratura accettata senza prove.** 241 campioni tutti fra 61 e 104 cm hanno prodotto una pendenza di 0,155, e il sistema l'ha scritta nella configurazione senza obiezioni. Una retta per l'origine su 43 cm di escursione è determinata da quella distanza e basta — e sbagliava nella direzione peggiore, pendenza troppo bassa cioè pavimento troppo alto, cioè persone in piedi scambiate per persone a terra. Correzione: sotto **due metri di escursione** la taratura fallisce e dice perché.

**4 · La finestra piena di tempo e vuota di prove.** Nella finestra della caduta entrano **solo** i fotogrammi in cui qualcuno è stato visto, e ne escono per età. Il collegamento USB della OAK-D 2 è caduto per cinque secondi (`X_LINK_ERROR`) in mezzo a una prova: dopo la riconnessione sono rimaste pochissime osservazioni sparse su venti secondi, tutte sotto il piano. Quota 1,0 su tre campioni, finestra «piena» per età, allarme sparato quando davanti non c'era più nessuno.

Tre correzioni: `CAMPIONI_MINIMI_CADUTA = 40` (a 8 fps in venti secondi ne arrivano ~160, un centinaio se la persona è distesa), l'evento che **racconta la finestra invece dell'istante** — perché quello vecchio diceva `persone: 0, a_terra: 0, confidenza: 0`, vero riguardo a quel millesimo di secondo e inutile per capire su cosa si fondasse l'allarme — e un nuovo evento `rilevamento_incerto` per quando la condizione c'è ma le prove no.

*E una quinta cosa, che è la stessa in un'altra forma.* La OAK-D non aveva il **contatore dei fotogrammi** che le EZVIZ hanno da questa mattina. «Rilevamento acceso» dice che l'interruttore è su, non che dall'altra parte del cavo arrivi qualcosa — e per la telecamera che deve accorgersi di una persona a terra è una differenza che si paga. Ora `fotogrammi` e `flusso_fermo_da_s` viaggiano nel battito.

*Una sesta, in piattaforma.* Un piano morto senza riferire l'esito dell'ultimo passo lascia la sua sessione «in corso» per i dieci minuti della scadenza. In quei dieci minuti chi preme «esegui subito» vede la pagina ricaricarsi e il robot non muoversi, e il registro non dice niente: nessun errore, nessun rifiuto, solo battiti vuoti. L'attesa è giusta — il piano va aspettato — ma **trattenere in silenzio no**. Ora, quando c'è davvero qualcuno in coda, lo si scrive.

## Piani che decidono, aspettano e si ripetono ✅

**Fatto fra il 27 e il 28 agosto 2026, e provato su robot vero.**

La richiesta era una visita guidata: *il robot aspetta all'ingresso, quando
arriva qualcuno chiede se vuole fare il giro, se dice sì lo accompagna in due
stanze con un video e le risposte sulla conoscenza del posto, se dice no lo
saluta, se non si capisce ridomanda. E ricomincia.*

Fino a quel momento un piano era una fila di passi consegnati uno dopo l'altro.
Mancavano tre cose: **decidere**, **aspettare** e **ricominciare**.

### La scelta che tiene in piedi il resto: niente salta all'indietro

`se` e `sempre:` **non arrivano all'esecutore**. Si compilano in passi di
controllo che tolgono roba dalla testa della coda:

| si scrive | diventa | fa |
|---|---|---|
| `se <verdetto>:` | `_ramo` | se il verdetto non è il suo, scarta il corpo |
| — | `_salta` | chiude un ramo preso: i fratelli non si guardano più |
| `sempre:` | `_sempre` | contrassegna il piano che si ricarica |
| `ricomincia` | `_ricomincia` | scarta quel che resta del giro |

Tutte e quattro le operazioni sono **scarti in avanti**. L'esecutore resta la
coda che era prima che i piani imparassero a decidere: non impara a saltare
all'indietro, impara solo a ricaricarsi quando si svuota.

Anche la riprova di una domanda non capita è un salto mancato: sta **dentro il
passo**, tre tentativi in tutto, invece di essere un ritorno indietro nel piano.
Due ragioni, e la seconda vale più della prima: l'esecutore resta una coda, e un
ciclo senza fondo davanti a una persona che non capisce la domanda non può
nascere.

### Il difetto trovato stampando la lista compilata

La prima versione faceva ramificare `se` sull'**ultimo verdetto**. Sembrava
ovvio, e la visita guidata lo rompe: dentro il ramo «sì» ci sono altre due
domande, che il verdetto lo sovrascrivono. Un visitatore che diceva **sì** alla
visita e **no** a «vuoi sapere altro?» avrebbe sentito «grazie della visita,
arrivederci» e subito dopo «va bene, buona giornata».

Un difetto che si manifesta solo su un percorso preciso — cioè in mezzo a una
visita vera, davanti a una persona — e che non si è visto leggendo il codice: si
è visto **stampando la lista compilata e seguendola con il dito**.

La correzione è la semantica che chiunque si aspetta da `se … se … se`: preso un
ramo, i fratelli non si guardano più. C'è una prova per ogni strada, e una che
verifica la proprietà generale — *nessun percorso dice due congedi*.

### Il verdetto è una funzione, non una chiamata al modello

Da una frase detta a voce a `si` / `no` / `non_capito`, con una lista di parole.
Non per risparmiare il giro dal modello — anche, ma non solo: un verdetto deciso
dal modello sarebbe **imprevedibile e improvabile**, e «forse» diventerebbe sì
un giorno e no un altro.

Il terzo esito è la ragione per cui il modulo esiste. Con due valori bisogna
scegliere cosa fare di «boh»: contarlo come no manda via chi era solo indeciso,
contarlo come sì trascina in giro chi non aveva capito la domanda. `non_capito`
non è un fallimento — fa ripetere la domanda.

**Misurato sul robot, su cinque risposte vere:**

| detto | verdetto |
|---|---|
| «Sì ti sento molto bene» | `si` |
| «no» | `no` |
| «Boh boh» ×3 | `non_capito` → il suo ramo |
| *(nessuno per 60 s)* | `nessuno` |

Tre risposte su cinque non erano interpretabili. Un sistema a due verdetti
avrebbe dovuto scegliere, e avrebbe scelto male tre volte su cinque.

Un ciclo domanda-risposta costa **7–12 secondi**, di cui 6–7,5 di solo
riconoscimento vocale. Tre tentativi falliti sono trentacinque secondi in cui
una persona sta ferma davanti a un robot: è il motivo per cui il limite è tre.

### `informazioni_qui`, e l'ambito che non si tocca

Un passo che chiede «cosa vuoi sapere?» e risponde **con la sola conoscenza del
posto in cui il robot si trova**, senza toccare l'interruttore globale
dell'ambito. Deliberato: una visita guidata che dovesse ricordarsi di rimettere
l'ambito com'era, il giorno che si interrompe a metà lascerebbe l'impianto in
modalità esposizione.

La risposta del modello **diventa un passo `say` del piano**, non una frase che
la piattaforma pronuncia per conto suo: passa dalla stessa strada di tutte le
altre, il volto si muove, l'esito torna, e se qualcuno ferma il piano nel
frattempo la frase non parte.

Provato con il modello vero: alla domanda «cosa si fa in cucina», risposta dalla
nota della stanza in **due secondi**.

### Verificato sul robot

Il giro completo, il 28 agosto:

```
attendi_persona → qualcuno (8 s)
«Vuoi fare un giro della casa?» → «Sì certo» → si
arrivato in cucina → play_media → «Vuoi informazioni?» → si
informazioni_qui → «La cucina è il luogo dove lo chef Roby opera.»
arrivato in soggiorno → congedo → il giro ricomincia
```

## Cinque difetti in un giorno, e uno era lo stesso in tre punti ✅

**28 agosto 2026.** La prima visita guidata vera ha trovato in un pomeriggio
tutto quello che le prove a tavolino non potevano trovare.

### «Fatto» detto quando era solo «cominciato»

Tre volte, in tre punti che non si parlano.

**`play_media`** riferiva riuscito all'avvio: il robot ha fatto partire il video
in cucina e ha chiesto «vuoi informazioni?» **nello stesso secondo**. La ragione
scritta nel codice — «un video di quattro minuti terrebbe in sospeso il piano
oltre la scadenza» — era vera quando era stata scritta e falsa adesso: la
scadenza sono dieci minuti **senza progressi**, non dieci in tutto. *Un commento
che spiega una cautela invecchia insieme alla cautela.*

**`say`** faceva lo stesso, e all'ultima tappa il `goto_location` è partito nel
millisecondo del congedo: il robot se n'è andato a metà saluto.

**Entrambi ora durano quanto la cosa che fanno**, con una rete di sicurezza
sotto la scadenza del piano — otto minuti per un contenuto — così un flusso
piantato produce un passo fallito visibile invece di una sessione che sparisce
in silenzio.

### La fila delle frasi, che deve stare in un posto solo

Tre `speak()` in **133 millisecondi**: l'annuncio d'arrivo dell'esecutore e i
due `say` del piano. E temi, quando gliene arriva una sopra l'altra, non ne
pronuncia nessuna — misurato tempo fa, scritto nel codice, e la difesa era una
proprietà `staParlando` che ogni chiamante doveva ricordarsi di controllare.

Nessuno dei tre aveva sbagliato: parlavano ognuno per conto suo e non sapevano
degli altri. **Una regola che vale solo se tutti se la ricordano non è una
regola.** La fila adesso sta in `VoiceGateway`, dove passano tutte: se temi non
accoda, accodiamo noi.

### La bocca che restava aperta

La bocca del volto si ferma quando l'insieme delle frasi in volo si svuota, e
l'insieme si svuotava **solo** su uno stato terminale del TTS. temi non sempre
ne manda uno: una `ask` è scaduta senza né `COMPLETED` né `ERROR`, quel
identificativo è rimasto dentro per sempre, e il robot ha continuato a muovere
le labbra in silenzio — visibile a occhio, invisibile nel codice.

Ogni frase ha ora una scadenza generosa — il triplo del parlato reale — e
scaduta si dà per conclusa **scrivendolo nel registro**. Con la fila, il difetto
sarebbe stato peggiore: nessuno avrebbe parlato più.

### Seicentosettantasette giri

Un `ask` fallito ha interrotto il giro, il piano è ricominciato subito, il nuovo
`goto_location` ha annullato quello ancora in volo, che è fallito. Ogni
fallimento produceva il successivo: **677 giri**, un'azione ogni due decimi di
secondo.

Lo spreco è la parte meno grave. In quella raffica il robot **non ha mai avuto
un istante per ascoltare**: «fermati» detto a voce non è stato ignorato, era
fisicamente irraggiungibile, e l'unica cosa che l'ha fermato è stato il pulsante
sulla pagina web.

Il limite non va messo dove il ciclo diventa costoso: va messo dove è ancora
possibile parlare. **Tre giri di fila senza nemmeno un passo riuscito**, poi il
piano si ferma e lo dice.

### «Stop» inghiottito da una domanda

Con una `ask` aperta, la risposta viene consumata prima che il riconoscitore di
comandi locali la veda. Nel registro:

```
«ferma il piano»            → non_capito → ripete la domanda
«vai alla base»             → non_capito → ripete la domanda
«voglio che Fermi il piano» → non_capito → ripete la domanda
«stop»                      → non_capito → ripete la domanda
```

Fermarlo è riuscito solo uscendo dal campo visivo del robot, dove non c'era
nessuna domanda ad assorbire le parole.

**Una parola d'arresto inghiottita da una domanda è il difetto peggiore che
questo sistema possa avere**: chi vuole fermare un robot lo dice, e se il robot
risponde «scusa, non ho capito» l'iniziativa resta a lui. L'arresto si guarda
adesso prima di tutto il resto, con una sola eccezione deliberata — se c'è un
video in scena, «basta» chiude il video e la visita prosegue, perché chi salta
un filmato vuole andare avanti.

Il prezzo: a una domanda non si può più rispondere «basta» intendendo «no». È il
verso giusto in cui sbagliare.

### Fermare, e non ricominciare

Il pulsante *Ferma* toglieva il piano in corso, e venti secondi dopo ne partiva
un altro: in coda c'era un «esegui subito» premuto poco prima. Da fuori è
indistinguibile da uno stop che non funziona.

Vale la pena dire **come** è stato trovato. Nel registro c'era questa riga:

```
12:12:23  1 esecuzione/i a mano in attesa — il dispositivo si dichiara occupato
```

l'avevo aggiunta il giorno prima per un'altra ragione — *trattenere in silenzio
è la cosa da non fare* — e senza di essa avremmo cercato il difetto nel
pulsante.

### E uno che non era un difetto del piano

`attendi_persona` falliva al primo tentativo e riusciva al secondo, con lo
stesso permesso e lo stesso robot: `detectionModeOn` riletto sulla riga dopo
`setDetectionModeOn` torna `false` perché il launcher non ha ancora applicato la
modifica. Il messaggio incolpava il permesso `SETTINGS` — causa vera in passato,
falsa quel giorno.

Adesso rilegge otto volte in un secondo, e se davvero non prende **dice cosa ha
visto** invece di indovinare perché.

## Il modello smette di essere un presupposto ✅

Fino al 6 ottobre il modello era LM Studio sulla porta 1234 di *questa* macchina. L'indirizzo e il nome erano già variabili d'ambiente, ma la chiave era scritta nel codice — `Authorization: "Bearer local"`, un segnaposto che LM Studio ignora — e bastava quello a rendere il sistema inseparabile dalla macchina su cui era nato.

Aprirlo è costato tre righe e ha scoperto due difetti che con un modello locale non si vedono.

**La chiave arrivava a metà delle chiamate.** `_chiama_llm` mandava `Authorization`, `stato_modello` — che interroga `/models` per la pagina di amministrazione — no. Con LM Studio la differenza non esiste. Con un gateway vero sarebbe comparsa nella forma più confondente possibile: **la pagina che dichiara il modello irraggiungibile mentre le generazioni funzionano**, cioè un 401 su `/models` e un robot che risponde benissimo. Le intestazioni adesso si costruiscono in un posto solo.

**Lo spegnimento del keepalive faceva l'opposto.** Il ciclo che tiene caldo il modello esiste perché LM Studio lo scarica dalla memoria; contro un modello remoto quella ragione non vale. Ma `DOMUSMIND_LLM_KEEPALIVE=0` non lo fermava: toglieva `time.sleep`, cioè una chiamata dopo l'altra senza respiro. **Il valore che una persona sceglie per dire «non farlo» era il peggiore di tutti.**

### Il banco di prova, e la conclusione tirata troppo presto

Con il modello staccabile si può finalmente chiedere: *quanto piccolo può essere?* Sei frasi con gli strumenti veri del temi — ventitré, con l'enum reale delle dieci stanze.

Qwen3-8B emette token di ragionamento, e si vedeva: da 3 a 12 secondi, con il robot che rinuncia a 8. `/no_think` portava la media da 5,6 a 2,0 secondi **senza cambiare il punteggio**, e avevo scritto che era gratis.

Non lo è. Allargando il campione:

```
« seguimi »   con /no_think  → nessun tool
              senza          → follow_me
```

Riproducibile, a temperatura zero, su due formulazioni. La misura non era sbagliata — era **troppo piccola per la conclusione che le avevo fatto portare**. È lo stesso errore della taratura del pavimento con 43 cm di escursione: duecento campioni non rimediano a mezzo metro di leva, e sei casi non rimediano a una capacità non provata.

Il confronto finale:

| | Qwen3-8B, locale | GPTOSS20B, remoto |
|---|---|---|
| corretti | 4-5 su 6 | **6 su 6** |
| media | 2,3 s | **0,7 s** |
| `portami in giardino` | inventa la stanza | rifiuta e risponde a parole |

**Un modello grande lontano batte un modello piccolo vicino**, viaggio di rete compreso. E l'8B sbaglia dove fa più impressione: **ignora l'`enum` dello schema**. Qui non fa danno — l'enum viene riespanso e riverificato sulla risposta, non solo dichiarato al modello, quindi la stanza inventata viene scartata — ma la persona sente «non ho capito» invece dell'elenco delle stanze che esistono. È la differenza fra una regola che sta nel codice e una che sta in un prompt, vista dal lato in cui conta.

`/no_think` resta, **condizionato al nome del modello**: una convenzione di Qwen, che su un altro sarebbe testo spurio in coda al prompt. E all'avvio la piattaforma dichiara di averlo aggiunto, perché un prompt modificato in silenzio è un prompt che fra sei mesi nessuno sa spiegare.

**Quello che si guadagna** non è la velocità: è che il cervello non è più un presupposto dell'installazione. La piattaforma può girare su un portatile senza GPU, e il modello stare dove c'è l'hardware — che è la condizione per portare il sistema fuori da questa scrivania.

## Sviluppi possibili

Non sono milestone e non hanno una data. Sono le cose che il sistema **potrebbe** fare, messe qui perché non vadano perse — e perché quando servirà una di queste, si riparta dal ragionamento già fatto invece che da zero.

### ~~La visita guidata come quarto oggetto di sistema~~ — risolta, e non come previsto ✅

*Questa voce diceva: la visita non è né un piano né un compito né una regola, e forse serve un `tappa(location, racconto, domanda)` che si espanda in tre passi esistenti.*

**Non è servito nessun oggetto nuovo, e nemmeno il passo `tappa`.** Sono bastati tre costrutti nel linguaggio — `sempre:`, `se <verdetto>:`, `ricomincia` — più due capacità, e la visita è **un piano come gli altri**. Il capitolo *«Piani che decidono, aspettano e si ripetono»* racconta com'è andata.

La previsione sbagliata è istruttiva: l'istinto era aggiungere un oggetto al sistema, e la strada giusta è stata rendere più espressivo quello che c'era. Un `tappa(…)` avrebbe funzionato per le visite e per niente altro; `se` e `sempre:` servono a qualunque piano.

Le due misure di allora invece hanno retto: un ciclo domanda-risposta costa 7–12 secondi (si diceva 11), quindi **una sola domanda per tappa**; e interpretare un «no» tocca alla piattaforma, non al robot.

### `analizza_immagine` come capacità della piattaforma

Per i dispositivi **senza acceleratore** — il temi, le EZVIZ — le immagini arrivano comunque alla piattaforma, e lì un piccolo modello ONNX può rispondere alla stessa domanda a cui la OAK-D risponde a bordo. Così la risposta non dipende da chi ha scattato, ma il costo in riservatezza si paga solo dove è inevitabile.

### Un modello unico, buono per i tool e per la visione

Valutazione, non implementazione, e **dopo M12**: un modello solo in memoria invece di due, su una macchina che già fatica. Il multimodale resta l'ultima scelta per le domande chiuse e ripetute — dove un modello specializzato è più veloce, misurabile, spiegabile e non trasmette immagini — e la prima per le domande che nessuno aveva previsto.

### Le cose piccole

| Cosa | Quando |
|---|---|
| **Una macchina sempre accesa** per la piattaforma | Prima di fidarsi di qualunque compito programmato: su un portatile che dorme, un promemoria delle otto non partirà mai. È un requisito di sistema, non un difetto |
| **Piani parametrici** — «vai in *{stanza}* e di' *{frase}*» | Quando la stessa procedura andrà salvata due volte per la seconda volta |
| **Salvare come piano una sequenza detta a voce** | Quando scrivere i piani a mano comincerà a pesare. Il verso giusto è che sia una persona a dare il nome, non il modello |
| **Lettura di targhe** con la OAK-D | Verificato che i modelli ci sono (`license-plate-detection` più `paddle-text-detection`/`recognition`). Fuori dallo scopo di questo progetto, annotato perché la domanda era stata posta |

---

## Dove siamo

**Da M0 a M12 sono tutte chiuse**, verifica notturna compresa. E dopo le milestone il sistema ha continuato a crescere per aggiunte misurate, ognuna col suo capitolo qui sopra: il volto, `set_speed`, le farmacie da un servizio vero, la persona a terra, il web, i contenuti multimediali, la conoscenza legata a un luogo, i cassetti, e i piani che decidono.

Al 28 agosto 2026, in casa:

| | |
|---|---|
| **piattaforma** | LLM locale; piani con rami, attese e ripetizione, modificabili e vincolati al dispositivo; compiti, regole, conoscenza e contenuti legati a un luogo con ambito globale/locale; email, client MCP, ricerca sul web |
| **temi** | 21 capacità, volto a nove espressioni, presenza, posizione a fonte unica, riproduzione di video/immagini/audio attesa fino alla fine, due cassetti con tastierino, frasi in fila |
| **OAK-D ×2** | una per stanza (`cameretta`, `studio`), presenza e `person_on_floor` dalla stessa rete, pavimento tarato per telecamera, contatore dei fotogrammi |
| **EZVIZ ×2** | giardino prato e terrazza, rilevamento di persona, contatore dei fotogrammi e guardia sul flusso fermo |
| **misurato** | 18 strumenti davanti al modello, con margine fino a una sessantina; 186 prove automatiche |

Resta **una cosa sola** che non è codice da scrivere:

- **una macchina sempre accesa** per la piattaforma. È un requisito di sistema, non un difetto: su un portatile che dorme un promemoria delle otto non partirà mai. Rimandato di proposito finché si sviluppa.

E una che non è nemmeno quello: **l'indirizzo del Mac cambia**. In due giorni è passato tre volte, e ogni volta ha fermato in silenzio robot, telecamere e agenti — che lo cercano a un indirizzo scritto nella loro configurazione. La prenotazione sul router è preparata; manca di spegnere l'indirizzo Wi-Fi privato di macOS, senza il quale la prenotazione punta a un MAC che il Mac smetterà di usare.

La domanda aperta sulla taratura **ha avuto risposta il 26 agosto, ed è no**: due telecamere identiche nella stessa stanza danno rette diverse quasi del doppio, quindi ogni montaggio va tarato. La seconda telecamera è verificata nei due versi — vede una persona a terra, non chiama caduta chi sta in piedi. Al suo posto restano due cose note:

- **il margine sotto la persona è ancora dedotto, non misurato.** Ha retto sulla seconda telecamera con oltre il doppio di margine, ma non è una costante: dipende dall'intervallo di distanze in cui si è camminato. Se una terza non tornasse, la strada è una taratura in due tempi — in piedi e sdraiato — invece di sommare `0,105`.
- **la persona seduta** — per terra o su una sedia bassa — sta fra i due casi provati, e non la risolve una soglia. Non è un difetto da correggere: è il limite di ciò che una sagoma dice.

E un'osservazione che non è software: **il collegamento USB della OAK-D 2 ha ceduto sotto carico** durante una prova. Due OAK-D sulla stessa macchina assorbono parecchio; prima di ritarare qualunque cosa attorno a quel sintomo, vale la pena provare un hub alimentato.

Tutto il resto è in *Sviluppi possibili*: sono cose che il sistema potrebbe fare, non cose che deve fare adesso.


## Cosa arriva dopo, e perché questa spina dorsale la regge

Quando la fase 1 gira, il resto si aggancia **senza riscrivere nulla**:

- lo **scheduler** è un altro produttore di azioni sullo stesso protocollo
- la **OAK-D** è un altro manifest
- il **RAG** è un tool in più nella lista
- le **regole evento → azione** consumano gli esiti che già viaggiano su `/continue`
- **stato ed eventi** (§4.2–4.3) riempiono due campi già presenti nel manifest

È il motivo per cui vale la pena costruire la spina dorsale per intero, anche se magra, invece di fare più funzioni su fondamenta parziali.
