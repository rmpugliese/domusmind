#!/bin/bash
#
# Accende e spegne DomusMind: la piattaforma e gli agenti dei dispositivi.
#
#     ./domusmind.sh avvia          tutto
#     ./domusmind.sh ferma          tutto
#     ./domusmind.sh stato          chi è vivo e da quanto
#     ./domusmind.sh log oakd       le ultime righe di uno
#     ./domusmind.sh riavvia ezviz  uno solo
#
# I **server MCP non compaiono**: li avvia e li ferma la piattaforma, che li
# tiene in un processo figlio. Un secondo posto da cui accenderli vorrebbe
# dire due processi che parlano alla stessa cosa.
#
# Il **modello linguistico** non compare per la ragione opposta: LM Studio è
# un'applicazione con la sua finestra, e spegnerla da uno script sorprenderebbe
# chi la sta guardando. Se non risponde, `avvia` lo dice e va acceso a mano.
set -u

QUI="$(cd "$(dirname "$0")" && pwd)"
REGISTRI="$QUI/.registri"
mkdir -p "$REGISTRI"

PYTHON_PIATTAFORMA="${PYTHON_PIATTAFORMA:-python3}"
# L'agente EZVIZ ha bisogno di opencv e ultralytics, che non stanno
# nell'ambiente della piattaforma: si può indicare un interprete suo.
# L'ambiente dedicato, se c'è. **Non è un vezzo**: opencv e ultralytics
# pesano più di un gigabyte e non hanno niente a che fare con la piattaforma,
# che gira con tre dipendenze in croce. Tenerli separati è ciò che permette
# di dire ancora che la piattaforma non ha dipendenze pesanti.
if [ -x "$QUI/ezviz/.venv/bin/python" ]; then
  PYTHON_EZVIZ="${PYTHON_EZVIZ:-$QUI/ezviz/.venv/bin/python}"
else
  PYTHON_EZVIZ="${PYTHON_EZVIZ:-python3}"
fi

# nome | cartella | comando
SERVIZI=(
  "piattaforma|$QUI/platform|$PYTHON_PIATTAFORMA -m uvicorn app.main:app --host 0.0.0.0 --port 8000"
  "oakd|$QUI|python3 oakd/agente.py --configurazione oakd/configurazione.json"
  "oakd2|$QUI|python3 oakd/agente.py --configurazione oakd/configurazione-2.json"
  "ezviz|$QUI|$PYTHON_EZVIZ ezviz/agente.py"
)

verde()  { printf "\033[32m%s\033[0m" "$1"; }
rosso()  { printf "\033[31m%s\033[0m" "$1"; }
grigio() { printf "\033[90m%s\033[0m" "$1"; }

campo() { echo "$1" | cut -d"|" -f"$2"; }

# **Si cerca per riga di comando, non per file di PID.** Un file resta
# indietro quando un processo muore male, e allora lo script dichiara vivo
# qualcosa che non c'è — che è il modo peggiore di sbagliare per uno strumento
# che serve proprio a sapere cosa sta girando.
pid_di() {
  case "$1" in
    piattaforma) pgrep -f "uvicorn app.main:app" | head -1 ;;
    # **Si distingue per il file di configurazione**, non per lo script: due
    # telecamere girano con lo stesso codice, e `pgrep -f "oakd/agente.py"`
    # troverebbe sempre la prima delle due.
    # Il modello dev'essere **la riga di comando intera**, non un pezzo.
    # Con il solo nome del file, `pgrep -f` ha trovato la shell che stava
    # eseguendo un comando in cui quel nome compariva, e `ferma` ha ucciso
    # sé stesso a metà sequenza. Cercare per riga di comando è giusto; cercare
    # per una parola che può capitare ovunque no.
    oakd)        pgrep -f "agente\.py --configurazione oakd/configurazione\.json"   | head -1 ;;
    oakd2)       pgrep -f "agente\.py --configurazione oakd/configurazione-2\.json" | head -1 ;;
    ezviz)       pgrep -f "ezviz/agente.py"      | head -1 ;;
  esac
}

avvia_uno() {
  local nome="$1" cartella="$2" comando="$3"
  if [ -n "$(pid_di "$nome")" ]; then
    echo "  $(grigio "· $nome già in esecuzione")"
    return
  fi
  ( cd "$cartella" && nohup $comando > "$REGISTRI/$nome.log" 2>&1 & )
  sleep 2
  if [ -n "$(pid_di "$nome")" ]; then
    echo "  $(verde "✓ $nome")"
  else
    echo "  $(rosso "✗ $nome non è partito") — $REGISTRI/$nome.log"
    tail -3 "$REGISTRI/$nome.log" | sed 's/^/      /'
  fi
}

ferma_uno() {
  local nome="$1" pid
  pid="$(pid_di "$nome")"
  if [ -z "$pid" ]; then
    echo "  $(grigio "· $nome non era in esecuzione")"
    return
  fi
  kill "$pid" 2>/dev/null
  # Un attimo per chiudere le cose per bene: l'agente della OAK-D deve fermare
  # la pipeline della telecamera, che uccisa a metà fa cadere il dispositivo.
  for _ in 1 2 3 4 5 6; do
    sleep 0.5
    [ -z "$(pid_di "$nome")" ] && break
  done
  if [ -n "$(pid_di "$nome")" ]; then
    kill -9 "$(pid_di "$nome")" 2>/dev/null
    echo "  $(rosso "✗ $nome fermato a forza")"
  else
    echo "  $(verde "✓ $nome fermato")"
  fi
}

modello_pronto() {
  curl -sS --max-time 3 http://127.0.0.1:1234/v1/models >/dev/null 2>&1
}

comando_avvia() {
  echo "Avvio:"
  if ! modello_pronto; then
    echo "  $(rosso "⚠ LM Studio non risponde su :1234") — la piattaforma parte"
    echo "    lo stesso, ma il robot sentirà «non trovo la piattaforma»."
    echo "    Accendilo con:  ~/.cache/lm-studio/bin/lms server start"
  fi
  for s in "${SERVIZI[@]}"; do
    [ -n "${1:-}" ] && [ "$(campo "$s" 1)" != "$1" ] && continue
    avvia_uno "$(campo "$s" 1)" "$(campo "$s" 2)" "$(campo "$s" 3)"
  done
}

comando_ferma() {
  echo "Arresto:"
  # Gli agenti prima, la piattaforma per ultima: così nessuno batte contro
  # una porta chiusa e i registri non si riempiono di errori di rete che non
  # sono errori.
  for nome in ezviz oakd2 oakd piattaforma; do
    [ -n "${1:-}" ] && [ "$nome" != "$1" ] && continue
    ferma_uno "$nome"
  done
}

comando_stato() {
  printf "%-14s %s\n" SERVIZIO STATO
  for s in "${SERVIZI[@]}"; do
    nome="$(campo "$s" 1)"
    pid="$(pid_di "$nome")"
    if [ -n "$pid" ]; then
      letture="$(ps -o %cpu=,etime= -p "$pid" | tr -s ' ')"
      # Il padding si calcola sul testo **senza** i codici di colore, che
      # occupano caratteri e non colonne: con `%-19s` su una stringa già
      # colorata le colonne finivano tutte storte.
      printf "%-14s " "$nome"; verde "in esecuzione"
      printf " %s\n" "$(echo "$letture" | awk '{printf "cpu %-6s da %s", $1, $2}')"
    else
      printf "%-14s " "$nome"; rosso "fermo"; echo
    fi
  done
  echo
  if modello_pronto; then
    echo "modello        $(verde "risponde su :1234")"
  else
    echo "modello        $(rosso "non risponde su :1234")"
  fi
  if curl -sS --max-time 3 http://127.0.0.1:8000/health >/dev/null 2>&1; then
    echo "piattaforma    $(verde "risponde su :8000")"
  else
    echo "piattaforma    $(rosso "non risponde su :8000")"
  fi
}

case "${1:-}" in
  avvia)   comando_avvia "${2:-}" ;;
  ferma)   comando_ferma "${2:-}" ;;
  riavvia) comando_ferma "${2:-}"; echo; comando_avvia "${2:-}" ;;
  stato)   comando_stato ;;
  log)     tail -n "${3:-40}" -f "$REGISTRI/${2:-piattaforma}.log" ;;
  *)
    echo "uso: $0 {avvia|ferma|riavvia|stato|log} [servizio]"
    echo "     servizi: piattaforma, oakd, oakd2, ezviz"
    exit 1 ;;
esac
