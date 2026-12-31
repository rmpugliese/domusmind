# Installare DomusMind e O.C.I.O. su una macchina nuova

Per chi non ha scritto questo codice. Serve una macchina **Ubuntu** con
Python 3.11 o più recente, collegata alla stessa rete del robot.

---

## In breve

```bash
./installa.sh
```

Lo script controlla la macchina, prepara i due ambienti, **verifica che i
servizi partano davvero**, crea la credenziale che collega il cruscotto alla
piattaforma e scrive i file di avvio automatico. Non chiede password, non ne
contiene, e si può rilanciare senza rompere niente.

Alla fine stampa **le tre cose che deve fare una persona**, con i comandi
pronti da copiare. Sono queste.

---

## 1. Installare i servizi *(serve la password di amministratore)*

```bash
sudo cp domusmind.service ocio.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now domusmind ocio
```

Da qui in poi i due programmi ripartono da soli dopo un riavvio o un
blackout. Si controllano con `systemctl status domusmind ocio`.

## 2. Il modello linguistico — **lo chiede lo script**

Durante l'installazione vengono chiesti l'indirizzo del modello, il suo nome e
la chiave. **La chiave non si vede mentre la si digita** e non viene
ristampata: finisce in `.env`, leggibile solo da chi installa.

Se il modello gira sulla stessa macchina con LM Studio, l'indirizzo è
`http://127.0.0.1:1234/v1` e la chiave si lascia vuota.

Subito dopo lo script **prova davvero a chiamarlo** e dice com'è andata. Se
qualcosa era sbagliato si corregge in `.env`, nella cartella principale, e poi
`sudo systemctl restart domusmind`.

Viene chiesto anche il **comune** dove si trova l'installazione: serve a
farmacie e meteo, quando qualcuno chiede «che tempo fa» senza dire dove.

Lo script dice se il modello risponde, e distingue i due casi:

- **nessuna risposta** → l'indirizzo è sbagliato, o la macchina non arriva lì;
- **risponde ma rifiuta la chiave** → l'indirizzo è giusto, è
  `DOMUSMIND_LLM_KEY` a essere sbagliata o mancante.

Sono due rimedi diversi, e confonderli fa cercare un guasto di rete dove c'è
solo una chiave sbagliata.

## 3. Creare il primo account del cruscotto

```bash
cd ocio && ./.venv/bin/python tools/utente.py crea \
     --nome "Nome Cognome" --utente ncognome --ruolo coordinatore
```

Stampa una password provvisoria **una volta sola**: va consegnata di persona e
cambiata al primo accesso, dal cruscotto stesso. Dopo il primo coordinatore,
gli altri account si fanno dalle pagine.

---

## Gli strumenti del modello (server MCP)

**Partono da soli con la piattaforma e non vanno configurati.** Sono elencati
in `platform/mcp.json`, usano solo la libreria standard di Python e trovano i
loro file da sé: non servono né installazioni né chiavi.

Oggi sono due — farmacie di turno e meteo (`locale`), e una ricerca sul web
(`web`) — ed entrambi sono in **sola lettura**: il modello può consultarli, non
può farci cambiare niente.

Lo script lo dice durante l'installazione, al punto 3b, con quanti strumenti
ciascuno mette a disposizione. Se un server non parte, la piattaforma parte lo
stesso: il robot perde quegli strumenti e nient'altro.

L'unica cosa che vogliono è **`CASA_COMUNE`**, che lo script chiede: serve a
farmacie e meteo quando qualcuno chiede «che tempo fa» senza dire dove.

## Dopo

| | |
|---|---|
| piattaforma — pagine tecniche, **fondo scuro** | `http://<indirizzo>:8000` |
| O.C.I.O. — cruscotto operatori, **fondo chiaro** | `http://<indirizzo>:8100` |

I due colori sono diversi di proposito: non si deve mai dubitare di quale dei
due sistemi si sta guardando.

⚠️ **Le sessioni viaggiano in chiaro.** Finché non c'è un certificato, queste
pagine restano in rete locale e non si espongono su internet.

---

## Il robot

Il robot va accoppiato **dopo** che la piattaforma gira: nelle sue
impostazioni si indica l'indirizzo `http://<indirizzo>:8000` e si usa il
codice di accoppiamento che la piattaforma mostra nelle sue pagine.

## Se qualcosa non va

Lo script si ferma e dice cosa manca, con il comando `apt` per rimediare. Gli
errori più comuni su una macchina nuova:

- **`manca il modulo venv`** → `sudo apt install python3-venv`
- **le dipendenze non si installano** → la macchina non ha internet
- **un servizio non parte** → lo script stampa le ultime righe del suo
  registro; per i servizi già installati, `journalctl -u domusmind -n 50`
