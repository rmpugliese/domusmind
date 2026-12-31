# Portare in aula quello che funziona a casa

Rifatto il 30 ottobre 2026, alle cinque del mattino, dopo la notte di prove.
Sostituisce l'esportazione del 28: quella conteneva i piani dell'aula, questa
contiene quelli di casa dopo la pulizia.

**La procedura passo per passo sta nella lista da spuntare.** Qui c'è solo cosa
contiene il file e quali valori riscrivere a mano.

---

## 1. Il codice

Il Mac è la copia buona. Fra il 28 e il 30 ottobre sono cambiati:

| file | cosa |
|---|---|
| `platform/app/agent.py` | **la correzione delle farmacie** — senza, il robot risponde «non ho informazioni» mentre uno strumento le ha |
| `platform/app/main.py` | una domanda senza risposta non interrompe più il piano |
| `platform/app/vista.py` | `POST /comandi/ferma` e la conservazione del registro |
| `platform/app/store.py` | sospensione dei compiti, filtro e scadenza degli eventi, chiusura delle righe |
| `platform/app/admin.py` | «Sospendi» sui compiti, tre viste sugli eventi, la × per nascondere un tipo |
| `platform/app/pagine.py` | le stesse cose, lato pagina |
| `platform/app/esecuzione.py` | `ferma` restituisce il piano che ha tolto |
| `platform/app/devices.py` | «fermato a voce» chiude l'ordine |
| `platform/app/models.py` | il commento che documentava il comportamento vecchio |
| `ocio/app/piattaforma.py` | `ferma` e `scrivi_conservazione` |
| `ocio/app/pagine.py` | Amministrazione, punti sulla mappa, ricarica a 5 s, vista «Cadute», pulsante Ferma, «Guarda adesso» per stanza |
| `ocio/app/pianta.py` | un punto per ogni destinazione del robot |
| `ocio/app/main.py` | le rotte nuove |
| `ocio/app/lingua.py` | tre correzioni di frase, più `taratura_fallita` e la conservazione |
| `tools/porta_contenuti.py` | questo strumento |
| le prove | `test_registro.py`, `test_sospendi_compito.py`, e tre aggiornate |

Poi: `sudo systemctl restart domusmind ocio`

**286 prove sulla piattaforma, 125 su OCIO.**

## 2. I contenuti

```bash
python3 tools/porta_contenuti.py importa contenuti-demo/contenuti-2026-10-30.json
```

**14 piani e 4 note.** Non sovrascrive: quello che c'è già lo salta e lo dice.

Due meritano una riga a parte:

**«Acquisisci immagine»** è un passo solo — `capture_image` — e lo esegue
qualunque dispositivo. Serve al pulsante «Guarda adesso» della mappa: senza quel
piano il pulsante c'è e non funziona.

**«Chiama il medico»** cita un contatto di casa, e in aula quel contatto non
esiste: va cambiata quella riga. Come, sotto.

I nove piani morti o doppioni della vecchia installazione **non sono nel file**:
se in aula ci sono ancora, vanno tolti là a mano.

Una nota è rimasta fuori di proposito: *Descrizione cucina*, legata al robot di
casa e a una stanza che non esiste più.

### Il piano da far vedere

**«Accoglienza in reception»** è l'unico che usa `sempre:` e `ricomincia`. Il
robot aspetta in reception, offre un giro, e quando finisce ricomincia da capo.
Per sempre, finché non lo fermi — e adesso lo si ferma anche da OCIO.

## 3. Da riscrivere a mano

**La regola.** Cita i dispositivi, e in aula sono altri:

| campo | a casa | in aula |
|---|---|---|
| nome | Persona a terra | uguale |
| tipo | evento | uguale |
| da_device | `oakd-e999444b` | **`oakd-5c957f17`** |
| evento | `person_on_floor` | uguale |
| ora_da / ora_a | vuoti | uguale |
| pausa_minuti | 10 | uguale |
| piano | Vai a vedere | uguale |
| su_device | `temi-d2f15f2b` | **`temi-12c62fe0`** |

**I compiti**, stesso discorso. A casa sono tre:

| ora | piano | stato |
|---|---|---|
| 07:00 | Riassunto della notte | attivo |
| 08:00 | Promemoria della terapia | attivo |
| 23:00 | Accendi il rilevamento | **sospeso** |

In aula creerei solo quello delle **08:00**. Gli altri due appartengono alla
sorveglianza notturna di casa, e il 23:00 spegnerebbe la demo il giorno dopo.

**L'anagrafe di OCIO.** In `/stanze`, «stanza paziente» deve dichiarare la
telecamera **e il robot** d'aula, con il **consenso di ripresa acceso**. Senza,
l'operatore non vede una sola immagine.

**La conservazione.** OCIO → Amministrazione. A casa: fotografie 3 giorni,
registro 3 giorni.

## 4. Quello che non si porta e va rifatto sull'hardware

- **Il codice dei cassetti**, che vive sul singolo robot come impronta.
- **La taratura della telecamera**: una persona cammina 30 secondi, da un metro
  a tre o quattro. Servono almeno 40 campioni e due metri di escursione.
- **Il rilevamento**, spento dopo ogni accensione di proposito.

### Il contatto della videochiamata

Tre passi, in quest'ordine, e il terzo è quello che il 30 ottobre ci ha fatto
perdere mezz'ora:

1. **Aggiungi il contatto** nella rubrica dell'account temi del robot. Sono
   account temi, non numeri di telefono.
2. **Riavvia l'app DomusMind.** Il robot manda l'elenco dei contatti **una volta
   sola, all'avvio**: finché non riparte, la piattaforma ragiona su una lista
   vecchia e sbaglia in tutte e due le direzioni — dice «eseguibile» per un nome
   che non esiste più, e «non eseguibile» per quello giusto.
3. **Leggi il nome esatto** e mettilo nel piano. A casa era
   `Roberto-Pugliese`, col trattino: `Roberto Pugliese` con lo spazio **non
   funziona**. L'unica cosa che il robot ignora è maiuscole e minuscole.

I nomi veri si leggono dalla pagina del dispositivo nell'amministrazione, dopo
il riavvio. Oppure dal registro dell'app, che li scrive in chiaro all'avvio:
`Contatti temi: 3 — …`.

Il nome **non deve essere uguale** fra aula e casa: basta che il piano citi
quello giusto per quel robot. Averlo uguale evita solo di modificare la riga.

## 5. Quello che resta aperto

- **`rilevamento_incerto`**: quattro volte in un'ora la notte del 29, anche dopo
  aver rifissato la telecamera. L'agente indica il collegamento USB. Non blocca
  niente, ma è l'unica cosa che può mordere durante la demo.
- **Il ramo `no` di «Vai a vedere»** non è mai stato esercitato. È un `say`.
- **Il modello `fast`** ogni tanto infila un'emoji o del testo grezzo in una
  frase che viene pronunciata.
- **L'archivio attribuisce al robot una stanza fissa**: le foto scattate in
  farmacia risultano «stanza paziente». Si risolve facendo portare all'immagine
  il luogo dello scatto — la piattaforma quel dato ce l'ha.
- **Il progetto non è sotto controllo di versione.** «Ultima versione» vuol dire
  «uguale alla copia sul Mac», verificata a mano con le impronte.
