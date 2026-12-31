# Totem — DomusMind su un vecchio telefono

*Analisi del 29 dicembre 2026, prima di scrivere una riga.*

## Cos'è, e cosa non è

Totem **non è una seconda applicazione**: è un **secondo corpo** per DomusMind.
Il sistema resta uno. Come la OAK-D e le EZVIZ sono DomusMind senza chiamarsi
così, un vecchio telefono appeso in cucina è DomusMind con un corpo diverso.

L'obiettivo dichiarato è **riusare telefoni che altrimenti stanno in un
cassetto**: fa tutto quello che fa il robot **tranne muoversi**.

`applicationId = it.agentifisici.totem`. Quello del robot —
`it.agentifisici.temi` — **non si tocca**: cambiarlo significherebbe app nuova
sul robot, riaccoppiamento e configurazione persa, e c'è già un commento in
`platform/app/main.py` che lo dice. I due identificativi diversi hanno anche un
vantaggio pratico: le due app **convivono**, quindi si prova il Totem mentre il
robot continua a lavorare.

## Il fatto che rende tutto questo possibile

**La piattaforma non sa cosa sia un temi.** Cercando «temi» in tutto il codice
della piattaforma si trovano sei righe, e sono tutte commenti, un titolo di
pagina e un valore di default: niente di funzionante.

Un dispositivo si presenta, dichiara un manifest — «ecco cosa so fare» — e la
piattaforma mette quelle capacità davanti al modello. Non era progettato per i
telefoni: è venuto fuori da solo dal meccanismo del manifest.

**Conseguenza: un telefono che dichiara sedici capacità invece di ventisette è
già oggi un dispositivo legittimo, senza toccare una riga di piattaforma.**

## La mappa delle 27 capacità

### Muoiono col corpo — 9

`goto_location` · `goto_home` · `follow_me` · `turn_by` · `tilt_head` ·
`set_speed` · `manda_mappa` · `apri_cassetto` · `chiudi_cassetto`

Sono le uniche che toccano `robot.goTo`, `robot.beWithMe`, `robot.turnBy`,
`robot.tiltAngle`, `robot.getMapData`. Su un telefono non esistono, e **non
vanno simulate**: semplicemente non compaiono nel manifest, e il modello non le
vede.

### Muore il cloud di temi — 2

`video_call` · `end_call`

`Videochiamata.kt` usa la telepresenza dell'SDK, che passa dai server di temi e
chiama contatti della loro rubrica. Su un telefono non c'è niente di tutto
questo. Si potrebbe rifare con WebRTC, ma è un altro progetto e non serve alla
versione 1.

### Funzionano già così come sono — 10

`play_media` · `stop_media` · `set_volume` · `pausa` · `imposta_timer` ·
`imposta_sveglia` · `annulla_suoneria` · `suonerie_impostate` · `stop` ·
`capture_image`

È la sorpresa buona dell'analisi. `Scena.kt` è `VideoView` + `MediaPlayer` +
`WebView`, cioè Android puro — **radio e video di YouTube funzionerebbero su un
telefono senza toccare niente**. `Sveglie.kt` usa `AlarmManager`, idem.
`capture_image` su un telefono è più facile che sul robot: la fotocamera c'è.

### Da reimplementare — 6

| capacità | sul temi | sul telefono |
|---|---|---|
| `say` | `TtsRequest` dell'SDK | `android.speech.tts`, presente su ogni telefono |
| `ask` | `Robot.AsrListener` | riconoscimento vocale: **è qui il lavoro** |
| `start_detection` / `stop_detection` | `robot.setDetectionModeOn` | fotocamera + rilevamento persone |
| `attendi_persona` / `fotografa_persona` | idem | idem |

**Totale su un telefono: 16 capacità su 27.** Dieci quasi gratis, sei da
scrivere.

## La linea di taglio: tre giunture, non un interruttore

La tentazione è un `flavor` di Gradle con dentro `if (sonoUnTelefono)`. **Non
va fatto**, per due ragioni:

1. Quel `se` non resta uno: diventa trenta, sparsi, e ognuno è un posto dove il
   telefono può comportarsi come un robot per sbaglio.
2. Soprattutto: **il manifest comincerebbe a mentire.** Dichiarerebbe le
   ventisette capacità di sempre e poi ne rifiuterebbe nove a runtime. Il
   modello vedrebbe strumenti che non funzionano, e il motivo per cui la
   piattaforma non sa cosa sia un temi andrebbe sprecato.

Il taglio giusto segue i tre punti dove l'app tocca davvero l'SDK:

**`Voce`** — parola di richiamo, ascolto, parlato.
Oggi `VoiceGateway.kt`: `addWakeupWordListener`, `addAsrListener`, `TtsRequest`,
`wakeup()`, `finishConversation()`. Due implementazioni.

**`Corpo`** — movimento, cassetto, inclinazione.
Oggi `RobotExecutor.kt`. Una sola implementazione, quella del temi. **Sul
telefono non esiste**, e le capacità che dipendono da lui non vengono
dichiarate.

**`Occhi`** — rilevamento di presenza.
Oggi `Presenza.kt`: `setDetectionModeOn`. Due implementazioni, o nessuna nella
versione 1.

E la regola che tiene insieme tutto: **il manifest si costruisce da quello che
i componenti installati dichiarano di saper fare**, non da una lista fissa.
`ManifestBuilder.kt` oggi è un elenco piatto di ventisette `put(capacita(...))`;
va reso componibile. A quel punto il manifest non può mentire, perché è
*derivato* dalla realtà invece che scritto a mano accanto ad essa.

## Il rischio vero, che non è il telefono

Il telefono è codice nuovo: se non funziona, non funziona e basta.

**Il rischio è rompere il robot che oggi funziona in casa tua.** Estrarre le
giunture vuol dire muovere codice provato sul campo — la voce, le azioni, la
presenza — che adesso regge una cosa che usi tutti i giorni.

Quindi la regola di lavoro, che non va negoziata:

> **L'implementazione temi è un'estrazione pura: nessun cambio di
> comportamento.** Si sposta codice, non si migliora mentre si sposta. La prova
> che è andata bene è che il robot continua a fare esattamente quello che
> faceva, verificato a voce sul campo, prima di scrivere una riga di Totem.

I 353 test della piattaforma non coprono l'app Android: lì la verifica è il
robot che parla.

## L'incognita vera: la parola di richiamo

È l'unica cosa che non si decide a tavolino, ed è il motivo per cui **serve un
telefono vero attaccato al Mac** prima di scegliere.

Il robot ha microfoni in array, cancellazione d'eco e il riconoscimento del
risveglio nel firmware. Un telefono ha un microfono e basta.

| via | costo | cosa compra |
|---|---|---|
| **Vosk** (offline, modello italiano ~45 MB) | da misurare sulla CPU | fa richiamo **e** trascrizione, non esce niente dal telefono — coerente con come è costruito il resto |
| **Porcupine** | gratis per uso personale | più leggero e preciso sul richiamo, ma serve comunque qualcosa per l'ascolto |
| **Tocco e parla** | zero | funziona subito, e perde esattamente la qualità che rende il temi un sostituto di Alexa |

Un punto a favore che vale ricordare: **un telefono riusato sta sempre
attaccato alla corrente.** Il consumo di batteria, che normalmente rende
impraticabile l'ascolto continuo, qui non è un problema.

## Ordine di lavoro proposto

1. **Leggere il telefono vero** con `adb`: modello, API, RAM, CPU. Le schede
   tecniche su internet mentono. `minSdk` dell'app è 23, cioè Android 6.0 del
   2015: i telefoni nel cassetto ci stanno quasi tutti.
2. **Estrarre le tre giunture** senza cambiare comportamento, e **verificare il
   robot a voce**.
3. **Manifest componibile**, e verificare di nuovo il robot: deve dichiarare le
   stesse 27.
4. **Totem versione 1 con tocco e parla**: 16 capacità, niente parola di
   richiamo. È già utile — radio, video, lista della spesa, sveglie, oroscopo —
   e dimostra tutta l'architettura.
5. **Misurare Vosk** su quel telefono. Se regge, la parola di richiamo si
   aggiunge senza rifare niente, perché la giuntura `Voce` è già lì.

I primi tre passi non producono niente di visibile e sono quelli che decidono
se il resto sarà facile o un inferno.

## Domande ancora aperte

- **Quali telefoni hai?** Decide la fattibilità di Vosk e quindi il punto 5.
- **Dove sta il Totem?** Cucina, camera, bagno. Cambia se lo schermo serve o se
  è solo una voce.
- **Più di uno?** La piattaforma gestisce già più dispositivi, ma due Totem che
  sentono la stessa frase e rispondono insieme è un problema vero da
  affrontare prima, non dopo.
