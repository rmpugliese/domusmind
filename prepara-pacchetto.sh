#!/usr/bin/env bash
#
# Prepara l'archivio da passare a chi installa su una macchina nuova.
#
#     ./prepara-pacchetto.sh
#
# Produce un `.tar.gz` con dentro quello che serve e **niente di quello che non
# deve viaggiare**. È la ragione per cui esiste invece di un «comprimi la
# cartella»: in questo progetto il `.env` contiene la chiave del gateway del
# modello, l'account EZVIZ e una password per la posta, e un archivio fatto a
# mano se le porta dietro senza che nessuno se ne accorga.
#
# Alla fine **controlla l'archivio già chiuso**, non la lista di cosa voleva
# metterci: se un segreto è passato lo si scopre qui e non sulla macchina di
# qualcun altro.

set -u

# **Niente scarti di macOS dentro l'archivio.** Senza questa riga `tar` affianca
# a ogni file con attributi estesi un gemello `._nome`, che su Linux non serve a
# niente e si vede: nel pacchetto del 19 ottobre sono arrivati sulla macchina
# dell'aula `._installa.sh`, `._platform`, `._ocio`. Innocui, ma chi apre la
# cartella per la prima volta non sa cosa siano e non può distinguerli dai file
# veri.
export COPYFILE_DISABLE=1

QUI="$(cd "$(dirname "$0")" && pwd)"
DATA="$(date +%Y-%m-%d)"
NOME="domusmind-$DATA"
FUORI="${1:-$QUI/pacchetti}"

verde()  { printf "\033[32m%s\033[0m\n" "$1"; }
rosso()  { printf "\033[31m%s\033[0m\n" "$1"; }
giallo() { printf "\033[33m%s\033[0m\n" "$1"; }
titolo() { printf "\n\033[1m%s\033[0m\n" "$1"; }
nota()   { printf "    %s\n" "$1"; }

mkdir -p "$FUORI"
ARCHIVIO="$FUORI/$NOME.tar.gz"


# ── cosa entra ─────────────────────────────────────────────────────────────
#
# **Elencato, non dedotto.** Un archivio costruito per esclusione prende anche
# le cartelle nate dopo che nessuno ha ancora pensato di escludere — e la
# prossima potrebbe contenere qualcosa di privato.

DENTRO=(
  platform                 # la piattaforma
  ocio                     # il cruscotto
  oakd                     # l'agente della telecamera di profondità
  tools                    # strumenti: chiavi cliente, clonazione del database
  installa.sh
  INSTALLAZIONE.md
)

# **`ezviz` non entra**: quelle telecamere non fanno parte della demo né di
# O.C.I.O., e il loro agente si porta dietro opencv e ultralytics, più di un
# gigabyte di dipendenze per qualcosa che nessuno accenderà.
#
# **`android` non entra come sorgente**, ma l'APK già costruito sì, se c'è:
# serve a installare l'applicazione sul robot, e compilarla richiede Android
# Studio che su una macchina di reparto non c'è.

ESCLUSI=(
  --exclude=.env --exclude='.env.*' --exclude='*.db' --exclude='*.db-*'
  --exclude=.venv --exclude=__pycache__ --exclude=.pytest_cache
  --exclude=immagini --exclude=contenuti --exclude=.registri
  --exclude='*.html' --exclude='*.log' --exclude=.DS_Store
  --exclude='*.service'
  # **Le cache degli strumenti non viaggiano.** Sono stato di esecuzione — il
  # meteo e le farmacie di dove gira la piattaforma — e contengono il comune
  # di casa. Non è una chiave, ma è un'informazione su una persona, e in un
  # archivio che va in un'aula non ci va. L'ha trovata il controllo dei valori
  # veri: non ci avrei pensato da solo.
  --exclude='.cache_*'
)


titolo "1. Controllo di avere tutto"

manca=0
for v in "${DENTRO[@]}"; do
  if [ -e "$QUI/$v" ]; then
    verde "  ✓ $v"
  else
    rosso "  ✗ manca $v"; manca=1
  fi
done
[ "$manca" -ne 0 ] && { rosso $'\nNon preparo un archivio incompleto.'; exit 1; }

APK="$QUI/android/app/build/outputs/apk/debug/app-debug.apk"
if [ -f "$APK" ]; then
  verde "  ✓ app del robot (app-debug.apk)"
else
  giallo "  ⚠ nessun APK costruito: l'archivio non conterrà l'app del robot"
fi


titolo "2. Preparo l'archivio"

STAGING="$(mktemp -d)"
trap 'rm -rf "$STAGING"' EXIT
mkdir -p "$STAGING/$NOME"

for v in "${DENTRO[@]}"; do
  if [ -d "$QUI/$v" ]; then
    tar -cf - "${ESCLUSI[@]}" -C "$QUI" "$v" | tar -xf - -C "$STAGING/$NOME"
  else
    cp "$QUI/$v" "$STAGING/$NOME/"
  fi
done

if [ -f "$APK" ]; then
  mkdir -p "$STAGING/$NOME/robot"
  cp "$APK" "$STAGING/$NOME/robot/domusmind.apk"
  cat > "$STAGING/$NOME/robot/LEGGIMI.txt" <<'APKNOTE'
L'applicazione da installare sul robot temi.

Si installa con adb, dal computer, con il robot sulla stessa rete e il
debug di rete acceso:

    adb connect <indirizzo-del-robot>:5555
    adb -s <indirizzo-del-robot>:5555 install -r domusmind.apk

Poi, sul robot, si apre l'applicazione e si indica l'indirizzo della
piattaforma (http://<indirizzo-della-macchina>:8000) e il codice di
accoppiamento che la piattaforma mostra nelle sue pagine.
APKNOTE
fi

# `.env.esempio` di OCIO è utile; il `.env` vero non deve esserci mai.
[ -f "$QUI/ocio/.env.esempio" ] && cp "$QUI/ocio/.env.esempio" "$STAGING/$NOME/ocio/"

( cd "$STAGING" && tar -czf "$ARCHIVIO" "$NOME" )
verde "  ✓ $ARCHIVIO"


# ── 3. il controllo che conta ──────────────────────────────────────────────
#
# **Si guarda dentro l'archivio chiuso.** Verificare la lista di cosa si
# voleva mettere non verifica niente: l'errore sta proprio nel passo in cui la
# lista diventa un file.

titolo "3. Controllo che non siano passati segreti"

ELENCO="$(tar -tzf "$ARCHIVIO")"
sporco=0

# I nomi: `.env.esempio` è un modello vuoto e **deve** esserci, il `.env` vero
# no. Distinguere i due è il motivo per cui il primo controllo che avevo
# scritto dava un falso allarme.
while IFS= read -r sospetto; do
  rosso "  ✗ nell'archivio c'è $sospetto"
  sporco=1
done < <(printf '%s\n' "$ELENCO" \
         | grep -E '(^|/)\.env$|\.db$|/\.venv/|/immagini/' || true)

# **Il contenuto si confronta con i segreti veri, non con quello che somiglia
# a un segreto.**
#
# Il primo tentativo cercava `DOMUSMIND_LLM_KEY=.+` e si accendeva sul
# manuale, dove quella riga è un esempio. Cercare i *valori* che stanno nel
# `.env` di questa macchina non ha falsi allarmi, e in più trova una chiave
# incollata per sbaglio in un file di appunti — che non si chiama `.env` e che
# nessun modello di nome avrebbe intercettato.
# **Non tutto quello che sta nel `.env` è un segreto**, e trattarlo come tale
# rende il controllo inutile: se si accende per il nome di un paese scritto
# in un commento, prima o poi qualcuno lo spegne — e allora non protegge più
# nemmeno dalle chiavi.
#
# Quindi due pesi: una credenziale ferma l'archivio, una configurazione lo fa
# solo notare.
e_un_segreto() {
  case "$1" in
    *KEY*|*PASSWORD*|*TOKEN*|*SECRET*|*CODICE*|*ACCOUNT*|*CHIAVE*) return 0 ;;
    *) return 1 ;;
  esac
}

if [ -f "$QUI/.env" ]; then
  trovati=0
  avvisati=""
  while IFS= read -r coppia; do
    nome="${coppia%%=*}"
    valore="${coppia#*=}"
    valore="$(printf '%s' "$valore" | tr -d '"'"'"'"')"
    # I valori corti o vuoti non si cercano: «587» o «true» comparirebbero
    # ovunque e renderebbero il controllo inutile a furia di gridare.
    [ "${#valore}" -lt 12 ] && continue
    if tar -xzOf "$ARCHIVIO" 2>/dev/null | grep -aqF -- "$valore"; then
      if e_un_segreto "$nome"; then
        # Non si stampa il valore: dirlo lo scriverebbe sul terminale, che è
        # esattamente il posto da cui si sta cercando di tenerlo fuori. Il
        # nome della variabile sì, altrimenti non si sa cosa cercare.
        rosso "  ✗ il valore di $nome è dentro l'archivio"
        trovati=$((trovati + 1))
      else
        avvisati="$avvisati $nome"
      fi
    fi
  done < <(grep -vE '^\s*#|^\s*$' "$QUI/.env")

  if [ -n "$avvisati" ]; then
    giallo "  ⚠ configurazione tua dentro l'archivio:$avvisati"
    nota "Non sono credenziali, ma sono cose su di te. Se non devono"
    nota "viaggiare, vanno tolte dai file prima di preparare il pacchetto."
  fi

  if [ "$trovati" -gt 0 ]; then
    sporco=1
  else
    verde "  ✓ nessuna credenziale è finita dentro"
  fi
else
  giallo "  ⚠ niente .env su questa macchina: non posso confrontare i segreti veri"
fi

if [ "$sporco" -ne 0 ]; then
  rm -f "$ARCHIVIO"
  rosso $'\nArchivio cancellato: non si spedisce.'
  exit 1
fi
verde "  ✓ nessun .env, nessun database, nessuna chiave"


titolo "Pronto"

peso="$(du -h "$ARCHIVIO" | cut -f1)"
quanti="$(printf '%s\n' "$ELENCO" | wc -l | tr -d ' ')"
cat <<FINE

  $ARCHIVIO   ($peso, $quanti file)

  Si passa com'è — chiavetta, posta, cartella condivisa. Poi, sulla macchina
  nuova:

      tar -xzf $NOME.tar.gz
      cd $NOME
      ./installa.sh

  Lo script spiega il resto. Le istruzioni per una persona stanno in
  INSTALLAZIONE.md, dentro l'archivio.

  ⚠ Nell'archivio NON ci sono chiavi, ed è voluto: ogni macchina ha le sue.
    L'indirizzo del modello, il suo nome, la chiave e il comune li **chiede
    lo script** durante l'installazione — la chiave senza mostrarla mentre si
    digita — e subito dopo prova davvero a chiamare il modello per dire se
    funziona.

FINE
