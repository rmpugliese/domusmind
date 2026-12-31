#!/usr/bin/env bash
#
# Installa DomusMind e O.C.I.O. su una macchina Ubuntu pulita.
#
#     ./installa.sh
#
# Pensato per essere eseguito da **qualcuno che non ha scritto questo codice**:
# controlla prima di fare, spiega cosa sta per succedere, e quando qualcosa non
# va dice cosa e come si rimedia invece di fermarsi con un errore di Python.
#
# **Non chiede password e non ne contiene.** Le due cose che non può indovinare
# — l'indirizzo del modello linguistico e la sua chiave — le chiede alla fine,
# e chi installa le scrive in un file. Se non le ha, l'installazione finisce lo
# stesso e il sistema parte: sarà il robot a dire che non trova il modello,
# che è un guasto visibile e rimediabile in un minuto.
#
# Si può rilanciare: non rifà quello che è già fatto e non cancella niente.

set -u

QUI="$(cd "$(dirname "$0")" && pwd)"
UTENTE="$(id -un)"

verde()  { printf "\033[32m%s\033[0m\n" "$1"; }
rosso()  { printf "\033[31m%s\033[0m\n" "$1"; }
giallo() { printf "\033[33m%s\033[0m\n" "$1"; }
titolo() { printf "\n\033[1m%s\033[0m\n" "$1"; }

fallito=0
manca() { rosso "  ✗ $1"; fallito=1; }
fatto()  { verde "  ✓ $1"; }
nota()   { printf "    %s\n" "$1"; }


# ── 1. c'è tutto quello che serve? ─────────────────────────────────────────
#
# **Si controlla prima di toccare qualcosa.** Un'installazione che fallisce a
# metà lascia una macchina in uno stato che nessuno sa descrivere, ed è molto
# peggio di una che si rifiuta di cominciare.

titolo "1. Controllo cosa c'è su questa macchina"

if ! command -v python3 >/dev/null 2>&1; then
  manca "python3 non c'è.  sudo apt install python3 python3-venv"
else
  versione="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
  if python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)'; then
    fatto "python3 $versione"
  else
    manca "python3 è $versione, ne serve almeno 3.11"
  fi
fi

# `venv` su Ubuntu è un pacchetto a parte, e la sua assenza si scopre solo
# provando: è il primo inciampo di chiunque installi su una macchina nuova.
if ! python3 -c 'import venv' >/dev/null 2>&1; then
  manca "manca il modulo venv.  sudo apt install python3-venv"
else
  fatto "python3-venv"
fi

command -v curl >/dev/null 2>&1 && fatto "curl" || manca "curl non c'è.  sudo apt install curl"

if command -v systemctl >/dev/null 2>&1; then
  fatto "systemd"
else
  giallo "  ⚠ systemd non c'è: niente avvio automatico, si userà ./domusmind.sh"
fi

for f in platform/requirements.txt ocio/requirements.txt platform/app/main.py ocio/app/main.py; do
  [ -f "$QUI/$f" ] || manca "manca il file $f — la cartella è incompleta"
done

if [ "$fallito" -ne 0 ]; then
  rosso $'\nNon comincio: sistema prima le righe con la ✗ qui sopra.'
  exit 1
fi


# ── 2. gli ambienti ────────────────────────────────────────────────────────

titolo "2. Preparo gli ambienti Python"

prepara() {
  local dove="$1" nome="$2"
  if [ ! -x "$QUI/$dove/.venv/bin/python" ]; then
    python3 -m venv "$QUI/$dove/.venv" || { manca "venv di $nome non creato"; return 1; }
  fi
  "$QUI/$dove/.venv/bin/pip" install -q --upgrade pip >/dev/null 2>&1
  if ! "$QUI/$dove/.venv/bin/pip" install -q -r "$QUI/$dove/requirements.txt"; then
    manca "dipendenze di $nome non installate (serve internet)"
    return 1
  fi
  fatto "$nome"
}

prepara platform piattaforma
prepara ocio "O.C.I.O."

# **Si verifica che siano davvero importabili**, non che pip non abbia
# protestato. `python-multipart` mancava nei requisiti di OCIO e il difetto si
# è visto solo alla prima installazione pulita: FastAPI lo pretende all'avvio,
# e senza, il cruscotto non parte affatto.
titolo "3. Verifico che partano davvero"

prova_avvio() {
  local dove="$1" nome="$2" porta="$3"
  local registro="/tmp/installa-$nome.log"

  # **Se la porta è già occupata, la prova non prova niente.** Risponderebbe
  # il processo di prima — magari con il codice di prima — e direbbe «✓».
  if curl -sS --max-time 2 "http://127.0.0.1:$porta/" >/dev/null 2>&1; then
    manca "$nome: la porta $porta è già occupata, non posso provare"
    nota "C'è già qualcosa in ascolto lì. Fermalo e rilancia."
    return
  fi

  # `setsid` mette il processo in un **gruppo suo**, così si può fermare
  # insieme ai figli. Senza, restavano vivi i server MCP che la piattaforma
  # avvia: li ho trovati ancora in esecuzione cinque ore dopo, con le porte
  # di prova ancora occupate — e al giro successivo la verifica parlava con
  # loro invece che con il codice nuovo.
  ( cd "$QUI/$dove" && exec setsid ./.venv/bin/python -m uvicorn app.main:app \
      --host 127.0.0.1 --port "$porta" --log-level warning > "$registro" 2>&1 ) &
  local pid=$!

  local vivo=""
  for _ in $(seq 1 15); do
    sleep 1
    curl -sS --max-time 2 "http://127.0.0.1:$porta/" >/dev/null 2>&1 && { vivo=1; break; }
  done

  # Si ferma **il gruppo**, non il solo processo: il segno meno davanti al pid
  # dice a kill «tutti quelli di questo gruppo», figli compresi.
  local gruppo
  gruppo="$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ')"
  [ -n "$gruppo" ] && kill -TERM -- "-$gruppo" 2>/dev/null
  for _ in 1 2 3 4 5 6; do
    sleep 0.5
    curl -sS --max-time 1 "http://127.0.0.1:$porta/" >/dev/null 2>&1 || break
  done
  [ -n "$gruppo" ] && kill -KILL -- "-$gruppo" 2>/dev/null
  wait "$pid" 2>/dev/null

  if [ -n "$vivo" ]; then
    # **Si verifica anche di aver pulito.** Una prova che lascia in piedi
    # quello che ha acceso rende falsa la prova successiva.
    if curl -sS --max-time 2 "http://127.0.0.1:$porta/" >/dev/null 2>&1; then
      giallo "  ⚠ $nome risponde, ma la prova non si è chiusa (porta $porta)"
      nota "Controlla con:  pgrep -af 'port $porta'"
    else
      fatto "$nome risponde"
    fi
  else
    manca "$nome non parte — le ultime righe:"
    tail -4 "$registro" | sed 's/^/      /'
  fi
}

prova_avvio platform piattaforma 8099
prova_avvio ocio ocio 8098

# **I server MCP si vedono, invece di partire in silenzio.**
#
# Partono da soli con la piattaforma, elencati in `platform/mcp.json`, e non
# hanno bisogno di configurazione: usano solo la libreria standard e trovano i
# loro file da soli. Ma finché nessuno lo scriveva, non c'era modo di sapere
# se fossero partiti, quanti fossero, e cosa mettessero davanti al modello —
# e un elenco di strumenti che il modello può usare non è un dettaglio da
# scoprire per caso.
titolo "3b. I server MCP (strumenti per il modello)"

if [ -f "$QUI/platform/mcp.json" ]; then
  righe="$(grep -aE "MCP «" /tmp/installa-piattaforma.log 2>/dev/null || true)"
  if [ -n "$righe" ]; then
    printf '%s\n' "$righe" | sed 's/.*MCP /  ✓ /' | while IFS= read -r r; do verde "$r"; done
  else
    giallo "  ⚠ configurati in platform/mcp.json, ma nessuno è partito"
    nota "Guarda /tmp/installa-piattaforma.log. Non impedisce alla"
    nota "piattaforma di funzionare: il robot perde solo quegli strumenti."
  fi
else
  nota "Nessun mcp.json: il modello non avrà strumenti esterni."
fi

if [ "$fallito" -ne 0 ]; then
  rosso $'\nMi fermo qui: i servizi non partono, installarli sarebbe inutile.'
  exit 1
fi


# ── 4. la chiave che lega i due ────────────────────────────────────────────
#
# OCIO legge dalla piattaforma con una credenziale sua. **Si emette qui e si
# scrive subito nel file che la userà**: non viene mostrata, perché una chiave
# che compare su uno schermo finisce in una fotografia di uno schermo.

titolo "4. Collego O.C.I.O. alla piattaforma"

if [ -f "$QUI/ocio/.env" ] && grep -q '^OCIO_CHIAVE=.\+' "$QUI/ocio/.env"; then
  fatto "la chiave c'era già (non la tocco)"
else
  CHIAVE="$("$QUI/platform/.venv/bin/python" - <<'PY'
import sys, pathlib
sys.path.insert(0, str(pathlib.Path.cwd() / "platform"))
from app import store
store.inizializza()
print(store.crea_cliente("O.C.I.O. — cruscotto"), end="")
PY
)"
  if [ -z "$CHIAVE" ]; then
    manca "non sono riuscito a creare la chiave cliente"
  else
    { echo "OCIO_PIATTAFORMA=http://127.0.0.1:8000"
      printf 'OCIO_CHIAVE=%s\n' "$CHIAVE"
      echo "OCIO_ESCLUDI=camera.ezviz"
    } > "$QUI/ocio/.env"
    chmod 600 "$QUI/ocio/.env"
    fatto "chiave creata e scritta in ocio/.env"
    nota "non viene mostrata: sta nel file, leggibile solo da $UTENTE"
  fi
fi


# ── 5. i servizi ───────────────────────────────────────────────────────────
#
# **Si scrivono i file e si dicono i comandi, non si esegue sudo.** Uno script
# che chiede la password di amministratore a chi lo lancia è uno script di cui
# bisogna fidarsi; così invece si vede cosa verrà installato prima di farlo.

titolo "5. Preparo i servizi di avvio automatico"

unit() {
  local nome="$1" descrizione="$2" dove="$3" porta="$4" dopo="$5"
  cat > "$QUI/$nome.service" <<UNIT
[Unit]
Description=$descrizione
Wants=network-online.target
After=network-online.target$dopo

[Service]
Type=simple
User=$UTENTE
Group=$UTENTE
WorkingDirectory=$QUI/$dove
ExecStart=$QUI/$dove/.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port $porta
Environment=PYTHONUNBUFFERED=1

# Un impianto che dipende da qualcuno che si ricordi di riavviarlo dopo un
# blackout non è un impianto.
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
  fatto "$nome.service"
}

unit domusmind "DomusMind — piattaforma agentica per agenti fisici" platform 8000 ""
unit ocio "O.C.I.O. — cruscotto per gli operatori" ocio 8100 " domusmind.service"


# ── 5b. le cose che lo script non può sapere ───────────────────────────────
#
# **Si chiedono, non si lasciano a un file da scrivere a mano.** Un `.env` da
# compilare per conto proprio è il punto in cui si sbaglia il nome di una
# variabile e si passa un'ora a cercare perché il robot non parla — ed è
# successo davvero, con `DOMUSMIND_LLM_URL` scambiata per `..._BASE_URL`.

titolo "5b. Le due cose che devo chiedere"

AMBIENTE="$QUI/.env"

ha() { [ -f "$AMBIENTE" ] && grep -qE "^$1=.+" "$AMBIENTE"; }

chiedi() {
  # $1 nome  $2 domanda  $3 suggerimento  $4 "segreto" per non mostrare
  local nome="$1" domanda="$2" suggerito="${3:-}" segreto="${4:-}" risposta=""
  if ha "$nome"; then
    fatto "$nome c'era già (non la tocco)"
    return
  fi
  if [ ! -t 0 ]; then
    giallo "  ⚠ $nome non impostata, e non posso chiederla (nessun terminale)"
    return
  fi
  if [ -n "$segreto" ]; then
    # **Non si mostra mentre si digita**, e non la si ristampa dopo: una
    # chiave che compare su uno schermo finisce in una fotografia di uno
    # schermo.
    read -r -s -p "    $domanda: " risposta < /dev/tty; echo
  else
    read -r -p "    $domanda${suggerito:+ [$suggerito]}: " risposta < /dev/tty
    risposta="${risposta:-$suggerito}"
  fi
  if [ -z "$risposta" ]; then
    giallo "  ⚠ $nome lasciata vuota"
    return
  fi
  printf '%s=%s\n' "$nome" "$risposta" >> "$AMBIENTE"
  chmod 600 "$AMBIENTE"
  fatto "$nome scritta in .env"
}

if [ ! -f "$AMBIENTE" ]; then
  { echo "# Scritto da installa.sh. Le chiavi stanno qui e **non** vanno copiate"
    echo "# su altre macchine: ognuna ha le sue."
  } > "$AMBIENTE"
  chmod 600 "$AMBIENTE"
fi

echo "  Il modello linguistico — senza, il robot non risponde a voce."
chiedi DOMUSMIND_LLM_URL   "indirizzo (…/v1)" "http://127.0.0.1:1234/v1"
chiedi DOMUSMIND_LLM_MODEL "nome del modello" "GPTOSS20B"
chiedi DOMUSMIND_LLM_KEY   "chiave (non si vedrà mentre la scrivi)" "" segreto

echo
echo "  Dove si trova questa installazione — serve a farmacie e meteo."
chiedi CASA_COMUNE "comune" ""


# ── 6. il modello c'è? ─────────────────────────────────────────────────────
#
# **Si guarda, non si dà per scontato.** Una piattaforma senza modello parte,
# risponde alle pagine e sembra sana: il guasto si scopre quando qualcuno
# parla al robot e non succede niente. Meglio saperlo adesso.

titolo "6. Il modello linguistico"

# **Il `.env` sta nella radice del progetto**, non dentro `platform/`. La
# piattaforma lo cerca prima qui e poi lì: cercarlo solo in `platform/` è
# l'errore che ho fatto io guardando una macchina già configurata, e che mi ha
# fatto dire «non c'è nessun modello» di un impianto che funzionava.
ambiente=""
for c in "$QUI/.env" "$QUI/platform/.env"; do
  [ -f "$c" ] && { ambiente="$c"; break; }
done

leggi() { [ -n "$ambiente" ] && grep -hE "^$1=" "$ambiente" | tail -1 | cut -d= -f2-; }

indirizzo="${DOMUSMIND_LLM_URL:-$(leggi DOMUSMIND_LLM_URL)}"
chiave="${DOMUSMIND_LLM_KEY:-$(leggi DOMUSMIND_LLM_KEY)}"
indirizzo="${indirizzo:-http://127.0.0.1:1234/v1}"

# **Si manda la chiave, e un 401 non è «non risponde».** Un gateway vivo che
# chiede le credenziali risponde 401: trattarlo come irraggiungibile fa
# cercare un guasto di rete dove c'è solo una chiave sbagliata. Sono due
# rimedi diversi e vanno detti diversi.
stato="$(curl -s -o /dev/null -w "%{http_code}" --max-time 8 \
          ${chiave:+-H "Authorization: Bearer $chiave"} "$indirizzo/models" 2>/dev/null)"

case "$stato" in
  200) fatto "risponde su $indirizzo" ;;
  401|403)
      giallo "  ⚠ $indirizzo risponde, ma rifiuta la chiave ($stato)"
      nota "Il modello c'è: è DOMUSMIND_LLM_KEY a essere sbagliata o assente." ;;
  000|"")
      giallo "  ⚠ nessuna risposta da $indirizzo"
      nota "La piattaforma parte lo stesso e le pagine funzionano, ma il robot"
      nota "non risponderà a voce. Vedi il punto 2 qui sotto." ;;
  *)  giallo "  ⚠ $indirizzo ha risposto $stato" ;;
esac


# ── 6. cosa resta da fare a una persona ────────────────────────────────────

titolo "Fatto. Restano tre cose, e le deve fare una persona."

cat <<ISTRUZIONI

  1) INSTALLARE I SERVIZI  — serve la password di amministratore

       sudo cp $QUI/domusmind.service $QUI/ocio.service /etc/systemd/system/
       sudo systemctl daemon-reload
       sudo systemctl enable --now domusmind ocio

     Poi si controlla:   systemctl status domusmind ocio

  2) IL MODELLO LINGUISTICO  — solo se il punto 6 qui sopra ha dato un avviso

     Le risposte che hai dato sono in .env, nella cartella principale. Se
     qualcosa era sbagliato, si corregge lì e poi:

       sudo systemctl restart domusmind

     Le variabili sono DOMUSMIND_LLM_URL, DOMUSMIND_LLM_MODEL e
     DOMUSMIND_LLM_KEY. Se il modello gira su questa stessa macchina con
     LM Studio, l'indirizzo è http://127.0.0.1:1234/v1 e la chiave non serve.

  3) IL PRIMO ACCOUNT DEL CRUSCOTTO

       cd $QUI/ocio && ./.venv/bin/python tools/utente.py crea \\
            --nome "Nome Cognome" --utente ncognome --ruolo coordinatore

     Stampa una password provvisoria **una volta sola**: va consegnata di
     persona e cambiata al primo accesso, dal cruscotto stesso.

  POI:
     piattaforma (tecnici)   http://$(hostname -I 2>/dev/null | awk '{print $1}'):8000
     O.C.I.O.    (operatori) http://$(hostname -I 2>/dev/null | awk '{print $1}'):8100

  ⚠ Le sessioni viaggiano in chiaro: tieni queste pagine in rete locale.

ISTRUZIONI
