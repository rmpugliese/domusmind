# Traguardo 0 — cosa c'è dentro un Samsung Galaxy A15

Misure fatte il **14 settembre 2026** su un **SM-A156B (Galaxy A15 5G), Android 16
(API 36)**, collegato via USB-C.

Lo scopo era una domanda sola, prima di scrivere una riga dell'agente: un
telefono Android può **ascoltare e parlare senza mandare niente fuori di casa**?
Se la risposta fosse stata no, il piano sarebbe cambiato — e cambiarlo prima
costa mezz'ora.

## Esito: sì

| misura | risultato |
|---|---|
| riconoscimento vocale italiano offline | **sì** — «Ciao come stai» trascritto in 4083 ms con Wi-Fi e dati **disabilitati** |
| sintesi vocale italiana offline | **sì** — 5158 ms senza rete, contro 5113 ms con rete |
| modello ASR `it-IT` | **già installato**, non è servito scaricarlo |
| voci italiane offline | **5** (`it-IT-language`, `it-it-x-{itb,itc,itd,kda}-local`) |
| motore TTS | `com.google.android.tts` |
| fotocamere | 4 — ma vedi «da riguardare» |
| esenzione ottimizzazione batteria | **no** |

L'agente può mantenere la promessa che è il suo unico vantaggio vero: né
l'audio, né il testo, né la voce escono dalla rete di casa.

## Perché la prima misura non valeva niente

Il primo giro è stato fatto con la modalità aereo attiva e ha dato un ottimo
risultato — che **non dimostrava niente**. La riga di controllo del rapporto
diceva:

```
connessione  Wi-Fi, internet raggiungibile: SÌ
```

**Su Android la modalità aereo non spegne il Wi-Fi** se era acceso: il sistema
se lo ricorda e lo riattiva. Con la rete su, un riconoscimento locale e uno
remoto danno lo stesso testo e sono indistinguibili.

La misura buona è stata fatta spegnendo le radio in modo verificabile, da `adb`
(`svc wifi disable`, `svc data disable`), e rileggendo la riga di controllo
finché non ha detto `connessione NESSUNA`. `adb` via USB continua a funzionare
con le radio spente — è la ragione per cui il cavo serviva davvero.

È lo stesso principio di tutto il progetto: **una bandiera non è una misura**.
`isOnDeviceRecognitionAvailable()` dice cosa il sistema dichiara, non cosa
succede quando ci provi.

## Quattro cose che l'agente dovrà fare per forza

**1. Scegliere la voce per nome.** Le voci italiane esistono in coppia,
`-local` e `-network`, con lo stesso identico aspetto nell'elenco. Se l'app
lascia scegliere al sistema, prima o poi prenderà quella di rete quando la rete
c'è, e la promessa salterà **in silenzio, continuando a funzionare** — il modo
peggiore di rompersi. La voce va fissata esplicitamente, e se la `-local` non
c'è l'agente lo deve dichiarare invece di ripiegare.

(In questa prova il sistema ha scelto da sé `it-IT-language`, che è locale. È
stata fortuna, non una garanzia.)

**2. Riprovare una volta su `ERROR_SERVER_DISCONNECTED`.** Il primo tentativo
di riconoscimento dopo il cambio di rete è fallito così, **in 11 millisecondi**;
il secondo, identico, ha funzionato. Un fallimento istantaneo alla prima
chiamata dopo che qualcosa è cambiato è la stessa famiglia di difetti già vista
sul temi con `detectionModeOn` letto troppo presto.

**3. Restare in primo piano.** Durante la prova della voce il log di sistema ha
scritto:

```
AS.AudioService: AudioHardening background playback
                 would be muted for com.google.android.tts, level: full
```

Android 16 zittisce l'audio delle app in secondo piano. Qui non è scattato
perché l'activity era davanti. **È un'ipotesi da una riga di log, non una
conclusione** — va verificata sull'agente vero, ma è una ragione in più per
tenere l'app a schermo come sul temi.

**4. Chiedere l'esenzione dalla batteria.** Risulta non concessa, e su Samsung
non basta: serve anche Batteria → Limiti uso in background → «App che non
entrano mai in sospensione». Non è codice, è una procedura d'installazione da
documentare — altrimenti il sintomo sarà «ogni tanto smette di rispondere» e lo
si cercherà nel posto sbagliato.

## Da riguardare

Il rapporto dà come massimo JPEG `2336x1080` sulla fotocamera posteriore, che
per questo sensore **non torna**: sa di modalità di compatibilità più che di
misura vera. Non è sulla strada critica di oggi; va rifatto quando si arriva
alle fotografie.

## Tempi misurati, da riusare

| cosa | quanto |
|---|---|
| apertura del microfono | 430-570 ms |
| riconoscimento, dalla pressione al testo | 4,1 s senza rete · 5,1 s con rete |
| TTS, avvio a freddo | 654 ms |
| TTS, avvio a caldo | 14-16 ms |
| TTS, 11 parole | 5,1 s |

Il TTS a caldo parte in 14 ms: la coda delle frasi va scritta lo stesso, per la
ragione già pagata sul temi — non è la latenza il problema, è che due `speak()`
sovrapposte si rovinano a vicenda.

## Come rifare le misure

```
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell pm grant it.agentifisici.misure android.permission.RECORD_AUDIO
adb logcat -s Misure
```

L'app non ha **nessuna dipendenza esterna**, nemmeno `androidx`: deve dire cosa
c'è dentro il telefono, e ogni libreria che si portasse dietro falserebbe la
misura.
