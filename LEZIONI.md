# Cinquantatré cose imparate sbagliando

Ogni riga qui sotto è costata una prova sul robot vero, o su una casa che
intanto doveva continuare a funzionare. **Nessuna sarebbe emersa da un
ragionamento a tavolino**, ed è il motivo per cui le scrivo: il valore di un
sistema che gira da mesi non è il codice, è questo.

Alcune sono errori miei che ho poi corretto, e li ho lasciati scritti al
presente. Un elenco di lezioni in cui l'autore ha sempre avuto ragione non
sarebbe un elenco di lezioni.

← [torna al progetto](README.md) · [il manuale](DOCUMENTAZIONE.md)

---

Ogni riga qui sotto è costata una prova sul robot vero. Nessuna sarebbe emersa da un test a tavolino.

**Il difetto peggiore non è il robot che sbaglia: è il robot che sbaglia e lo racconta al contrario.** Tre difetti diversi hanno prodotto lo stesso sintomo — un fallimento annunciato a voce che non era mai avvenuto. In un sistema di assistenza è la classe di guasti che conta più di tutte.

**La wake word ferma il robot da sola**, 158 ms dopo. Un `abort` subito dopo una wake word non è un fallimento: è l'utente che ha chiamato.

**Il launcher di temi si prende il primo piano quando vuole.** I listener dell'SDK vanno legati alla vita del processo, non alla visibilità di un'activity — da qui il servizio in primo piano.

**Con `OVERRIDE_NLU` la conversazione è nostra, e va chiusa.** Senza `finishConversation()` la rotella di temi gira all'infinito sopra la nostra schermata e il robot sembra bloccato.

**`optString` di `org.json` restituisce la stringa `"null"`** per un null JSON. Il robot ha pronunciato «null» ad alta voce.

**Il modello scrive per uno schermo anche quando gli chiedi di non farlo.** Ha letto ad alta voce gli asterischi e nove trattini di un elenco. Il prompt è un'indicazione, la ripulitura del testo è una garanzia.

**LM Studio scarica il modello dalla memoria** dopo un po' di inattività, e ricaricarlo supera il timeout del robot. La piattaforma lo tiene caldo da sé.

**«Non succede niente» non è una diagnosi.** `setDetectionModeOn()` non sollevava niente e non faceva niente, e ne avevo concluso che il launcher 16405 non avesse la people detection. Sbagliato: erano **tre no-op impilati** — la distanza a zero, il permesso `SETTINGS` negato, e il metadata che permette di chiederlo assente dal nostro manifest. Tutte e tre le chiamate rispondevano «riuscito», e da fuori sono indistinguibili da una funzione che non esiste. La detection funziona: `DETECTED`, distanza da 1,29 m a 0,54 m, `LOST`. Quando l'SDK inghiotte gli errori, l'unica difesa è **rileggere lo stato** invece di dedurlo dall'assenza di eventi — e quella lettura è costata cinque minuti il giorno in cui l'ho fatta, dopo mesi di conclusione sbagliata scritta nei documenti.

**`CameraInfo.orientation` non dice come raddrizzare la foto.** Dichiara 90°, ma il driver ha già fatto la sua parte: la rotazione giusta è 180°, e si scopre solo guardando l'immagine. La prima foto è uscita capovolta, la seconda di traverso.

**`inSampleSize` sa solo dimezzare.** Da 4208 px ci si ferma a 2104, che è il doppio del necessario: 394 KB invece di 90. L'ultimo tratto va fatto con una `Matrix`, insieme alla rotazione, per non tenere due bitmap in memoria.

**I callback di `Camera` tornano sul Looper del thread che ha chiamato `open()`.** Aprirla dal thread di rete, dove arriva l'azione, vuol dire una foto che non torna mai. Va aperta sul thread principale.

**Il modello passa argomenti che non esistono.** A `capture_image`, che di parametri non ne ha, ha passato `location="cucina"`. Innocuo lì, non in generale: gli argomenti non dichiarati vengono ora scartati prima di arrivare al robot.

**Una chiave che funziona a metà è peggio di una che manca.** La chiamata di generazione mandava `Authorization`, quella che chiede l'elenco dei modelli no. Con LM Studio, che la chiave la ignora, la differenza non esisteva; con un gateway vero il risultato sarebbe stato il peggiore possibile da capire — la pagina di amministrazione che dichiara il modello irraggiungibile mentre il robot ci parla benissimo, cioè un 401 su `/models` e le generazioni che funzionano. Le intestazioni adesso si costruiscono in un posto solo.

**Il valore con cui si dice «non farlo» era il peggiore di tutti.** `DOMUSMIND_LLM_KEEPALIVE=0` non spegneva il ciclo che tiene caldo il modello: ne toglieva la pausa, cioè una chiamata dopo l'altra senza respiro. Chiunque avesse voluto disattivarlo avrebbe ottenuto l'opposto. Adesso zero lo spegne, e lo dice nel registro.

**Sei casi non bastano a dire «stessa accuratezza».** Misurando Qwen3-8B avevo concluso che spegnere i token di ragionamento con `/no_think` fosse gratis: tre volte più veloce, nessun errore in più. Il campione però non comprendeva «seguimi», che con `/no_think` smette di chiamare `follow_me` — riproducibile, a temperatura zero, su due formulazioni. La misura non era sbagliata: era **troppo piccola per la conclusione che le avevo fatto portare**, e la differenza fra le due cose si vede solo allargando il campione.

**Un modello grande lontano batte un modello piccolo vicino.** GPTOSS20B attraverso internet: 6 casi su 6, 0,7 s di media. Qwen3-8B sulla macchina stessa: 4-5 su 6, 2,3 s. Il viaggio di rete costa molto meno di quanto costi un modello piccolo — e soprattutto l'8B **ignora gli `enum` dello schema**, inventandosi stanze che non esistono. Lì la piattaforma lo ferma (l'enum viene riespanso e riverificato sulla risposta, non solo dichiarato al modello), ma la persona sente «non ho capito» invece dell'elenco delle stanze vere.

**Il fast-path che sa fare una cosa sola non deve toccare le frasi che ne chiedono due.** A «vai in cucina e di' che la cena è pronta» ha riconosciuto la prima metà, è partito, e la seconda metà **non è arrivata a nessuno** — né alla piattaforma né all'LLM. Non è che il robot l'abbia ignorata: non l'ha mai vista. Ora una frase con una congiunzione passa intera alla piattaforma; lo stop resta l'unica eccezione, perché fermarsi non deve mai dipendere dalla rete.

**`START_STICKY` fa ripetere il saluto.** Quando il processo muore — dopo un aggiornamento dell'app — Android ricrea il servizio, e il robot ricominciava da capo: due «sono pronto» a un secondo di distanza si sentono come una balbuzie. Il momento da riconoscere non è l'accensione ma la morte del processo, quindi il timestamp dell'ultimo saluto sta su disco.

**gpt-oss-20b emette una sola `tool_call` per turno.** Il protocollo OpenAI ne prevede una lista, e le sequenze dovevano nascere da lì; misurato, il modello ne restituisce sempre una, con e senza `parallel_tool_calls`. A «vai in cucina e di' che la cena è pronta» tornava solo lo spostamento. La sequenza va quindi **chiesta come oggetto** — un tool `plan` con l'elenco dei passi — ed è finita per essere la soluzione migliore: un piano si legge, si mostra, si salva e si riesegue.

**Un piano non va dimenticato quando finiscono i passi, ma quando arriva l'ultimo esito.** Buttarlo via appena consegnato l'ultimo passo sembrava naturale: l'esito arrivava e non trovava più nessuno ad aspettarlo, e il compito programmato restava per sempre "consegnato" — fino al riarmo, che lo faceva **ripartire**. Un promemoria che si ripete da solo è il modo più rapido per far spegnere un assistente.

**Un piano salvato può diventare falso senza che nessuno lo tocchi.** Basta rinominare una stanza sulla mappa — cosa già successa qui. Per questo i piani programmati si rivalidano contro il manifest **a ogni esecuzione**, non solo quando li si scrive.

**Il battito cancellava l'indirizzo IP ogni venti secondi.** Passava `None` a `segna_visto`, e la rubrica di §5.1 — l'unico posto in cui si legge dove sta il robot, quello che serve a ritrovarlo quando il DHCP glielo cambia — si svuotava da sola. Un guasto introdotto da una funzione che non c'entrava niente, trovato solo perché accoppiando un secondo dispositivo si guardava la stessa colonna.

**`getWidth()` su un flusso già codificato restituisce numeri senza senso.** Per un fotogramma da 1920×1080 la OAK-D dichiarava 111618×111632. Quei due numeri finiscono sotto la miniatura in amministrazione, e una didascalia falsa è peggio di nessuna didascalia: le dimensioni si leggono dall'intestazione del JPEG, che è il file vero.

**depthai 3 non è depthai 2.** `pip install depthai` porta la 3.x, con un'API di pipeline diversa: niente `XLinkOut`, niente `getOutputQueue`, si passa da `pipeline.start()` e `createOutputQueue()`. Il codice scritto guardando la documentazione della 2.x compila e non funziona.

**Uscire da una pipeline depthai mentre lavora fa andare in crash la telecamera.** Con tanto di dump su disco. Si chiude con `stop()` e poi `wait()`, non lasciando fare al `with`.

**Un rilevatore di presenza acceso di default è una cosa che nessuno vuole in casa.** Non per il carico, per quello che significa: una telecamera che comincia a guardare appena si accende il computer. È un'azione che qualcuno decide — a mano o programmata — e lo stato «sta guardando» va scritto in cima alla sua pagina, dove chi vive lì lo può verificare senza chiedere a nessuno.

**Un parser che indovina i nomi dei parametri regge finché le azioni sono due.** L'editor dei piani deduceva il parametro dall'azione con un elenco fisso — `say` vuole `text`, tutto il resto `location` — e alla terza capacità con un parametro testuale `send_email: guarda questa foto` è finito dentro `location`. Il piano è stato **salvato senza un lamento** ed è fallito solo quando è partito. Ora il nome si legge dal catalogo vero, e l'errore si vede mentre si scrive.

**Durante una videochiamata il robot non ti sente.** Il launcher si prende schermo e microfono, e la wake word non arriva più all'app: quaranta secondi di chiamata senza una sola frase. Il battito però continua, quindi la piattaforma può ancora dare ordini — riattaccare da remoto funziona, riattaccare a voce no.

**Un flag aggiornato dopo un'uscita anticipata non si aggiorna mai.** `inChiamata` veniva impostato dopo la riga che esce quando l'azione è già stata riferita: dal primo `STARTED` in poi nessuno stato successivo lo toccava più, e il robot sarebbe rimasto convinto di essere in chiamata per sempre. Trovato leggendo i log di una prova andata bene.

**Il modello non ha un orologio, e se ne inventa uno.** Alla domanda «che ore sono?» rispondeva con un'ora qualsiasi, detta con la stessa sicurezza con cui inventa i fatti. Su un sistema che ricorda le medicine è fra i danni peggiori che possa fare: data e ora vanno messe nel prompt a ogni turno.

**Ma dargliele non è bastato: gli serve la frase già pronta.** Con «adesso è lunedì 17 agosto 2026» ha risposto «lunedì **quindici** agosto» — riscrive il numero in lettere e lo sbaglia. Chiedendogli di usare le cifre ha perso il mese: «oggi è il 17 del 2026». Ha funzionato solo scrivendo nel prompt la risposta esatta da copiare. **Segue le regole di formattazione alla lettera e in modo maldestro, ma copia bene** — la stessa forma della soluzione trovata per le sequenze, dove abbiamo smesso di chiedergli di comporre. I calcoli invece li fa: «quanto manca a mezzogiorno» era giusto al minuto.

**Il timore sulla lunghezza dell'elenco degli strumenti era infondato, e adesso lo sappiamo.** Rimisurato sul sistema vero — manifest reale, tutte le barriere, uno strumento MCP che viene davvero eseguito — la scelta non peggiora da 18 a 42 strumenti. A cedere è il **tempo**: circa cinquanta millesimi di caso peggiore per ogni strumento in più, che è il prefill di un prompt che si allunga. Il budget del robot è di otto secondi, quindi il tetto sta intorno ai sessanta strumenti: tre o quattro server MCP piccoli, non mezzo mondo. Il rischio vero, semmai, non è il numero ma la **somiglianza**: due strumenti che fanno quasi la stessa cosa confondono più di venti che fanno cose diverse.

**Una costante scelta per un uso, ereditata da un secondo uso, non dà errore: riduce in silenzio la probabilità di vedere la cosa per cui il sistema esiste.** La confidenza minima di YOLO era 0,6, tarata sulla presenza — dove ogni rilevamento sta sopra 0,89. Sulla persona **a terra** la mediana è 0,73 e il quinto percentile 0,53: quel filtro buttava via un fotogramma su cinque proprio nel caso che conta. La prima caduta vera è passata con 0,69, a nove centesimi dalla soglia. Funzionava per fortuna. Le due domande hanno protezioni diverse — «c'è qualcuno» non ne ha, «qualcuno è a terra» deve stare sotto il piano del pavimento per venti secondi — e quindi meritano soglie diverse.

**Quando l'hardware dice di no, chiedere una seconda volta.** `StereoDepth` rifiutava di partire con «does not have stereo pair available», che significa «questa telecamera non misura la profondità». Falso: le due camere mono c'erano, la calibrazione pure — baseline, intrinseci, estrinseci. Vuoto era solo il campo dell'EEPROM che *dichiara* la coppia. Mancava l'etichetta, non l'hardware, e fermarsi a quel messaggio avrebbe fatto costruire una pipeline a due modelli per ottenere molto meno.

**Venti secondi di silenzio dopo un comando si leggono come «non funziona».** Il rilevamento si accendeva davvero, la telecamera vedeva già la persona, e la pagina continuava a dire «spento» fino al battito successivo. Chi guarda conclude che è rotto, e ha ragione: l'unica cosa che poteva vedere diceva così. Il rimedio non è far indovinare alla piattaforma — è che il dispositivo batta **subito dopo** aver eseguito qualcosa, invece che a orologio.

**Non indovinare una durata: aspettare un segnale.** Il ritorno a riposo era a sei secondi fissi, e allo scadere chiamava `finishConversation()` — che zittisce il robot. Con le risposte brevi non si vedeva niente; è bastato che un servizio esterno restituisse due frasi perché la lettura venisse **troncata a metà**. Ora si ascolta lo stato del TTS e si riparte su `COMPLETED`. Nota che il difetto aveva due metà: oltre ad aspettare la fine, bisogna **annullare i timer già in coda** quando si comincia a parlare, o scattano lo stesso.

**Le interfacce dell'SDK di temi non sono lambda Kotlin.** `OnDetectionDataChangedListener`, `OnTelepresenceEventChangedListener`, `TtsListener`: tutte e tre vanno scritte come `object : … { override fun … }`. Tre volte lo stesso errore in due giorni, ogni volta scoperto dal compilatore con un messaggio poco chiaro (`does not have constructors`).

**Una regola che deve valere sta nel codice, non in un commento né in un prompt.** Imparata quattro volte in un giorno, in quattro sottosistemi diversi. `PlatformClient` diceva «riportate voi gli esiti sul thread principale»: due call site su tre lo facevano, il terzo era `/continue` — cioè **ogni passo di un piano dopo il primo** — e il tastierino del cassetto è morto nascendo. In ambito locale, la riga di prompt «senza sapere dove sei, non cercare sul web» non ha retto: ha retto togliergli gli strumenti. `salva(configurazione)` con un percorso predefinito ha sovrascritto la configurazione della prima telecamera con quella della seconda, la seconda volta che succedeva. E la taratura del pavimento accettava senza obiezioni una misura presa su mezzo metro di escursione.

**Un guasto nel gestore non deve poter essere scambiato per un guasto di rete.** La callback girava dentro il `try` della chiamata HTTP, quindi l'eccezione del tastierino è stata raccolta dalla `catch` degli errori di rete: il robot ha annunciato **«Piattaforma non raggiungibile» un millisecondo dopo aver ricevuto una risposta perfetta**. Consegnando la callback dal Looper, esce dal `try` da sé — la correzione giusta risolve due cose invece di una.

**Un valore predefinito giusto per un caso su due è una trappola, non una comodità.** Con una telecamera sola `CONFIGURAZIONE` come percorso predefinito era ovvio e innocuo. Con due, ogni chiamata che se lo dimentica scrive sull'altra. Il rimedio non è ricordarsene: è togliere il predefinito e rendere il parametro obbligatorio.

**Una finestra piena di tempo può essere vuota di prove.** Nella finestra della caduta entrano solo i fotogrammi in cui qualcuno è stato visto, e ne escono per età: cadendo il collegamento USB sono rimaste tre osservazioni sparse su venti secondi, tutte sotto il piano, quota 1,0. L'allarme è partito quando davanti non c'era più nessuno — e l'evento riportava i numeri dell'**istante** (`persone: 0, a_terra: 0`) invece di quelli della finestra, quindi non permetteva neanche di capire su cosa si fondasse. Un evento deve raccontare la prova che lo ha prodotto, e servono un minimo di campioni oltre al minimo di tempo.

**Un'attesa legittima, se è silenziosa, si legge come un guasto.** Un piano morto senza riferire l'ultimo esito lascia la sua sessione «in corso» per dieci minuti, e in quei dieci minuti «esegui subito» ricarica la pagina e non succede niente: nessun errore, nessun rifiuto, solo battiti vuoti. Aspettare era giusto; tacere no.

**Due telecamere identiche nella stessa stanza non danno la stessa misura.** La retta della persona in piedi è `0,145·Z` su una e `0,082·Z` sull'altra: dipende da quanto sono alte e inclinate. Ogni montaggio va tarato, e la taratura va fatta **camminando anche lontano** — 241 campioni tutti entro un metro producono una pendenza sbagliata per difetto, cioè un pavimento troppo alto, cioè persone in piedi scambiate per persone a terra.

**Un codice di sicurezza non deve poter arrivare al modello.** Quello dei cassetti non entra nel manifest, non nel battito, non nella conoscenza, e sul disco c'è solo un SHA-256 con un sale. Per la stessa ragione `apri_cassetto` è disponibile ai piani — che li scrive una persona — e **non alla voce**: un modello locale che durante una chiacchierata decide di aprire il cassetto dei farmaci è un rischio che non vale la pena correre.

**Senza sensore non si dice «aperto».** I cassetti degli studenti non ne hanno uno, quindi lo stato si chiama `comandato_aperto`: il sistema sa di aver mandato il comando, non sa com'è finita. È la stessa disciplina della posizione del robot — dichiarare quello che si sa, non quello che si spera.

**Un passo che dice «fatto» quando ha solo detto «cominciato» rompe tutto ciò che viene dopo.** Trovato tre volte lo stesso giorno, in tre punti diversi. `play_media` riferiva «riuscito» all'avvio, e il robot faceva la domanda della tappa successiva **sopra** al video che aveva appena lanciato. `say` faceva lo stesso, e all'ultima tappa di una visita il `goto_location` è partito nello stesso millisecondo del congedo: il robot se n'è andato a metà saluto. La ragione scritta nel codice — «un video di quattro minuti terrebbe in sospeso il piano oltre la scadenza» — era vera quando era stata scritta e falsa adesso, perché la scadenza sono dieci minuti **senza progressi**, non dieci minuti in tutto. Un commento che spiega una cautela invecchia insieme alla cautela.

**Se il dispositivo non accoda, accodi tu — e non chiedendolo a chi chiama.** temi non mette le frasi in fila: una `speak()` sopra un'altra le rovina entrambe, misurato a 202 ms di distanza. La difesa era una proprietà `staParlando` che ogni chiamante doveva controllare. È durata finché i chiamanti erano pochi: alla fine di una visita guidata sono partite **tre frasi in 133 millisecondi** — l'annuncio d'arrivo, la descrizione della stanza, il congedo — e il robot non ne ha pronunciata nessuna. Nessuno aveva sbagliato: non sapevano l'uno dell'altro. La fila adesso sta nel punto da cui passano tutte.

**Un insieme che si svuota solo su un evento esterno prima o poi non si svuota.** La bocca del volto si ferma quando l'insieme delle frasi in volo è vuoto, e l'insieme si svuotava solo su uno stato terminale del TTS — che temi non sempre manda. Bastava una frase senza `COMPLETED` perché il robot continuasse a muovere le labbra in silenzio, per sempre. Ogni voce di quell'insieme ha ora una scadenza generosa: sbagliare per eccesso costa qualche secondo di bocca ferma, non chiudere affatto costa un volto rotto fino al riavvio.

**Un ciclo che si autoalimenta si mangia il canale con cui gli diresti di smettere.** Un piano `sempre:` con un passo che falliva subito ha fatto **677 giri in pochi minuti**: ogni fallimento faceva ricominciare il giro, e il nuovo comando annullava quello ancora in volo, che falliva. Lo spreco è la parte meno grave: con un'azione ogni due decimi di secondo il robot non ha mai avuto un istante per ascoltare, e «fermati» detto a voce è diventato **fisicamente irraggiungibile**. Il limite non va messo dove il ciclo diventa costoso, va messo dove è ancora possibile parlare: tre giri.

**Una parola d'arresto non deve poter essere inghiottita da una domanda.** Con una `ask` aperta, la risposta veniva consumata prima che il riconoscitore di comandi locali la vedesse: «stop», «fermati», «ferma il piano» diventavano risposte a una domanda sì/no, incomprensibili, e il robot reagiva **ripetendo la domanda**. Fermarlo è riuscito solo uscendo dal suo campo visivo. Il prezzo della correzione è che a una domanda non si può più rispondere «basta» intendendo «no»: è il verso giusto in cui sbagliare.

**Fermare vuol dire anche non ricominciare.** Il pulsante toglieva il piano in corso e venti secondi dopo ne partiva un altro, perché in coda c'era un «esegui subito» premuto poco prima e nessuno lo toglieva. Da fuori è indistinguibile da uno stop che non funziona — e chi sta cercando di fermare un robot non deve trovarsi a indovinare.

**Rileggere uno stato subito dopo averlo scritto è una domanda fatta troppo presto.** `setDetectionModeOn(true, 2f)` seguito da `detectionModeOn` sulla riga dopo torna `false` anche quando funziona: il launcher ci mette un attimo. Il messaggio d'errore incolpava il permesso `SETTINGS` — una causa vera in passato e falsa quel giorno — mandando chi legge a controllare la cosa giusta nel posto sbagliato. **Dire cosa si è visto, non cosa si suppone.**

**Il modello locale inventa con sicurezza.** Interrogato su un ente di ricerca che conosco bene ha risposto con tre affermazioni false e nessuna esitazione — e le avrei credute, se non avessi saputo. È la ragione per cui la base di conoscenza non è una funzione in più: è la risposta a questo. E per cui, nel prompt, la riga «non inventare quello che qui non è scritto» conta quanto le note stesse — con quella, alla domanda su un farmaco non annotato risponde «non ho informazioni», invece di inventarsi un orario.
